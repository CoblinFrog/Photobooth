"""Transport boundary for Supabase Realtime Broadcast."""
import asyncio, logging, threading
from typing import Callable
log=logging.getLogger(__name__)

class Transport:
    def start(self): raise NotImplementedError
    def send_state(self, state: dict): raise NotImplementedError
    def on_command(self, callback: Callable[[dict],None]): raise NotImplementedError
    def close(self): pass

class RealtimeTransport(Transport):
    """One async Realtime channel, isolated on a reconnecting worker thread."""
    def __init__(self, url: str, anon_key: str, session_id: str):
        self.url=url.rstrip("/"); self.key=anon_key; self.channel_name=f"booth-{session_id}"; self.callback=None
        self.loop=None; self.channel=None; self.thread=None; self.ready=threading.Event(); self.stop_event=threading.Event(); self.online=False
    def on_command(self, callback): self.callback=callback
    def start(self):
        if self.thread: return
        self.thread=threading.Thread(target=self._thread_main,daemon=True,name="supabase-realtime"); self.thread.start()
    def _thread_main(self):
        try: asyncio.run(self._connect_forever())
        except Exception: log.exception("Realtime transport stopped")
    async def _connect_forever(self):
        self.loop=asyncio.get_running_loop(); delay=1
        async def token_callback(): return self.key
        while not self.stop_event.is_set():
            try:
                from realtime import BroadcastMessage, RealtimeChannelOptions, connect_once
                options=RealtimeChannelOptions().broadcast(ack=False,listen_self=False).private(False)
                async with connect_once(f"{self.url}/realtime/v1",token_callback) as client:
                    async with client.channel(self.channel_name,options) as channel:
                        self.channel=channel;self.online=True;self.ready.set();delay=1
                        receiver=asyncio.create_task(self._receive(channel,BroadcastMessage))
                        stopper=asyncio.create_task(asyncio.to_thread(self.stop_event.wait))
                        done,pending=await asyncio.wait({receiver,stopper},return_when=asyncio.FIRST_COMPLETED)
                        for task in pending: task.cancel()
                        if pending: await asyncio.gather(*pending,return_exceptions=True)
                        if stopper in done and self.stop_event.is_set(): break
                        if receiver in done:
                            error=receiver.exception()
                            if error: raise error
                            raise ConnectionError("Realtime message stream ended")
            except asyncio.CancelledError: raise
            except Exception as exc:
                self.online=False;self.channel=None
                if self.stop_event.is_set(): break
                log.warning("Realtime reconnecting: %s",exc)
                for _ in range(delay*10):
                    if self.stop_event.is_set(): break
                    await asyncio.sleep(.1)
                delay=min(delay*2,30)
        self.online=False;self.channel=None
    async def _receive(self,channel,message_type):
        async for message in channel.messages:
            if not isinstance(message,message_type): continue
            event=getattr(message,"event",None)
            if event!="cmd": continue
            payload=getattr(message,"payload",None)
            if hasattr(payload,"model_dump"): payload=payload.model_dump()
            if hasattr(payload,"__dict__"): payload=vars(payload)
            if isinstance(payload,dict) and self.callback:
                try: self.callback(payload)
                except Exception: log.exception("Invalid Realtime command")
    def send_state(self,state):
        if not self.online or not self.channel or not self.loop: return
        async def send():
            try: await self.channel.send_broadcast("state",state)
            except Exception: log.exception("Could not broadcast state")
        asyncio.run_coroutine_threadsafe(send(),self.loop)
    def close(self): self.stop_event.set()
