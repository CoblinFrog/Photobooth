import argparse, time
from pathlib import Path
from booth.camera.fake import FakeCamera

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--fake",action="store_true");args=parser.parse_args()
    if args.fake:
        from booth.camera.fake import FakeCamera as Camera
    else:
        from booth.camera.gphoto import GPhotoCamera as Camera
    camera=Camera();camera.connect();start=time.monotonic();n=0
    try:
        for _ in range(10): camera.preview_frame();n+=1;time.sleep(.067)
        elapsed=time.monotonic()-start;print(f"Preview frame size: {len(camera.preview_frame())} bytes; fps: {n/elapsed:.1f}")
        out=Path("data/camera-test.jpg");camera.capture(out);camera.preview_frame();print(f"Captured: {out.resolve()}")
    finally:camera.close()
if __name__=="__main__":main()
