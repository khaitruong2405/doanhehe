"""Select explicit FPS trial settings; build/flash remains a separate action."""
import argparse
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]


def replace_setting(text,key,value):
    pattern=rf'^(?:{re.escape(key)}=.*|# {re.escape(key)} is not set)$'
    line=f'# {key} is not set' if value is False else f'{key}={value}'
    return re.sub(pattern,line,text,flags=re.M) if re.search(pattern,text,re.M) else text.rstrip()+'\n'+line+'\n'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--cpu',type=int,choices=(160,240),required=True)
    parser.add_argument('--send-buffer',type=int,choices=(5760,16384),required=True)
    parser.add_argument('--resolution',choices=('VGA','QVGA'),required=True)
    args=parser.parse_args()
    for name in ('sdkconfig','sdkconfig.defaults'):
        path=ROOT/name
        original=path.read_text(encoding='utf-8')
        text=original
        for freq in (160,240):
            text=replace_setting(text,f'CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_{freq}','y' if freq==args.cpu else False)
        text=replace_setting(text,'CONFIG_LWIP_TCP_SND_BUF_DEFAULT',args.send_buffer)
        if name=='sdkconfig':
            text=replace_setting(text,'CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ',args.cpu)
            for freq in (160,240):
                text=replace_setting(text,f'CONFIG_ESP32S3_DEFAULT_CPU_FREQ_{freq}','y' if freq==args.cpu else False)
            text=replace_setting(text,'CONFIG_ESP32S3_DEFAULT_CPU_FREQ_MHZ',args.cpu)
            if 'CONFIG_TCP_SND_BUF_DEFAULT=' in text:
                text=replace_setting(text,'CONFIG_TCP_SND_BUF_DEFAULT',args.send_buffer)
        if text!=original:path.write_text(text,encoding='utf-8')
    width,height=(640,480) if args.resolution=='VGA' else (320,240)
    path=ROOT/'include/camera_capture.h'
    text=path.read_text()
    text=re.sub(r'#define ADAS_CAMERA_WIDTH \d+',f'#define ADAS_CAMERA_WIDTH {width}',text)
    text=re.sub(r'#define ADAS_CAMERA_HEIGHT \d+',f'#define ADAS_CAMERA_HEIGHT {height}',text)
    path.write_text(text)
    path=ROOT/'main/camera_capture.c'
    text=path.read_text()
    text=re.sub(r'\.frame_size = FRAMESIZE_(?:VGA|QVGA)',f'.frame_size = FRAMESIZE_{args.resolution}',text)
    text=re.sub(r'OV2640 ready, (?:VGA|QVGA) \d+x\d+',f'OV2640 ready, {args.resolution} {width}x{height}',text)
    path.write_text(text)
    print(json.dumps({'cpu_mhz':args.cpu,'tcp_send_buffer_bytes':args.send_buffer,'width':width,'height':height,'jpeg_quality':10}))


if __name__=='__main__':main()
