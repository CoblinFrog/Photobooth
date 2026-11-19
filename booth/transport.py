"""Transport boundary for Supabase Realtime Broadcast."""
import asyncio, logging, os, threading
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
        self.loop=None; self.channel=None; self.client=None; self.thread=None; self.ready=threading.Event(); self.stop_event=threading.Event(); self.online=False
    def on_command(self, callback): self.callback=callback
    def start(self):
        if self.thread: return
        self.thread=threading.Thread(target=self._thread_main,daemon=True,name="supabase-realtime"); self.thread.start()
    def _thread_main(self):
        try: asyncio.run(self._connect_forever())
        except Exception: log.exception("Realtime transport stopped")
    async def _connect_forever(self):
        import certifi
        os.environ.setdefault("SSL_CERT_FILE",certifi.where())
        from realtime import AsyncRealtimeClient
        self.loop=asyncio.get_running_loop(); delay=1
        options={"config":{"broadcast":{"ack":False,"self":False},"presence":{"key":"","enabled":False},"private":False}}
        while not self.stop_event.is_set():
            client=None
            try:
                client=AsyncRealtimeClient(f"{self.url}/realtime/v1",token=self.key,auto_reconnect=True)
                self.client=client
                await client.connect()
                channel=client.channel(self.channel_name,options)
                channel.on_broadcast("cmd",self._on_command_message)
                await channel.subscribe(self._on_subscribe_state)
                self.channel=channel
                self.online=bool(client.is_connected and channel.is_joined)
                self.ready.set();delay=1
                while not self.stop_event.is_set():
                    self.online=bool(client.is_connected and channel.is_joined)
                    await asyncio.sleep(1)
            except asyncio.CancelledError: raise
            except Exception as exc:
                self.online=False;self.channel=None
                if self.stop_event.is_set(): break
                log.warning("Realtime reconnecting: %s",exc)
                for _ in range(delay*10):
                    if self.stop_event.is_set(): break
                    await asyncio.sleep(.1)
                delay=min(delay*2,30)
            finally:
                self.online=False;self.channel=None;self.client=None
                if client:
                    try: await client.remove_all_channels()
                    except Exception:
                        try: await client.close()
                        except Exception: pass
        self.online=False
    def _on_subscribe_state(self,status,error=None):
        self.online=str(status).upper().endswith("SUBSCRIBED") and error is None
        if error: log.warning("Realtime channel subscription state %s: %s",status,error)
    def _on_command_message(self,message):
        if not isinstance(message,dict) or message.get("event")!="cmd": return
        payload=message.get("payload")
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
