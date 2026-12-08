"""Offline YOLO benchmark: same frames, model and confidence for each profile."""
import argparse,csv,time
from pathlib import Path
import cv2,numpy as np
from datetime import datetime
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("video",help="Local test video")
    parser.add_argument("--frames",type=int,default=100)
    args=parser.parse_args()
    import torch
    from ultralytics import YOLO
    root=Path(__file__).resolve().parents[2]
    model_path=root/"ma_nguon/hieu_chinh_va_day_lai/yolo/Model/autonomous_vehicle.pt"
    cap=cv2.VideoCapture(args.video)
    frames=[]
    while len(frames)<args.frames:
        ok,frame=cap.read()
        if not ok:break
        frames.append(cv2.resize(frame,(320,240)))
    cap.release()
    if not frames:raise SystemExit("No readable frames")
    device=0 if torch.cuda.is_available() else "cpu"
    profiles=[(640,False),(320,False)]+([(320,True),(256,True)] if device==0 else [])
    out=root/"data_chay"/"ket_qua"/("fcw_benchmark_"+datetime.now().strftime("%Y%m%d_%H%M%S")+".csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w",newline="",encoding="utf-8") as stream:
        writer=csv.writer(stream)
        writer.writerow(["imgsz","precision","frames","mean_ms","p95_ms","fps","detections","mean_conf","error"])
        for size,half in profiles:
            model=None
            try:
                model=YOLO(str(model_path))
                options=dict(imgsz=size,half=half,device=device,conf=.45,verbose=False)
                for frame in frames[:10]:model.predict(frame,**options)
                times=[];scores=[]
                for frame in frames:
                    if device==0:torch.cuda.synchronize()
                    start=time.perf_counter()
                    result=model.predict(frame,**options)[0]
                    scores.extend(result.boxes.conf.cpu().tolist())
                    if device==0:torch.cuda.synchronize()
                    times.append((time.perf_counter()-start)*1000)
                mean=float(np.mean(times))
                row=[size,"FP16" if half else "FP32",len(times),round(mean,2),round(float(np.percentile(times,95)),2),round(1000/mean,2),len(scores),round(float(np.mean(scores)),4) if scores else "", ""]
            except Exception as exc:row=[size,"FP16" if half else "FP32",0,"","","","","",str(exc)]
            finally:
                del model
                if device==0:torch.cuda.empty_cache()
            writer.writerow(row);stream.flush();print(row,flush=True)
    print(out)
if __name__=="__main__":main()
