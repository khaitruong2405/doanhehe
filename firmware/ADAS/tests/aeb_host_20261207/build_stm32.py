#!/usr/bin/env python3
"""Cross-compile exactly the objects listed in CubeIDE Debug/objects.list, no flash."""
import argparse,shlex,subprocess,tempfile,shutil
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument("--ttc",type=int,choices=(0,1),default=1)
p.add_argument("--isolation",type=int,choices=(0,1),default=0)
p.add_argument("--output",type=Path,help="Save linked ELF to an explicit path (no flash)")
a=p.parse_args()
root=Path(__file__).resolve().parents[2]
incs=["Core/Inc","Drivers/STM32F1xx_HAL_Driver/Inc","Drivers/STM32F1xx_HAL_Driver/Inc/Legacy","Drivers/CMSIS/Device/ST/STM32F1xx/Include","Drivers/CMSIS/Include"]
cpu=["-mcpu=cortex-m3","-mfloat-abi=soft","-mthumb"]
flags=cpu+["-DDEBUG","-DUSE_HAL_DRIVER","-DSTM32F103xB",f"-DAEB_TTC_ACTUATION={a.ttc}",f"-DRADAR_ISOLATION_DIAGNOSTICS={a.isolation}","-O0","-ffunction-sections","-fdata-sections","--specs=nano.specs"]+["-I"+str(root/i) for i in incs]
with tempfile.TemporaryDirectory(prefix="adas-arm-") as d:
    out=Path(d)
    objects=[]
    for n,obj in enumerate(shlex.split((root/"Debug/objects.list").read_text())):
        stem=root/Path(obj)
        src=next((stem.with_suffix(s) for s in (".c",".s",".S") if stem.with_suffix(s).is_file()),None)
        if src is None:
            raise FileNotFoundError(stem)
        dst=out/(str(n)+".o")
        extra=["-std=gnu11","-Wall"] if src.suffix==".c" else []
        subprocess.run(["arm-none-eabi-gcc",*flags,*extra,"-c",str(src),"-o",str(dst)],check=True)
        objects.append(str(dst))
    elf=out/"ADAS_F103.elf"
    subprocess.run(["arm-none-eabi-gcc",*cpu,"-T",str(root/"STM32F103C8TX_FLASH.ld"),"--specs=nosys.specs","--specs=nano.specs","-Wl,--gc-sections","-static",*objects,"-Wl,--start-group","-lc","-lm","-Wl,--end-group","-o",str(elf)],check=True)
    subprocess.run(["arm-none-eabi-size",str(elf)],check=True)
    if a.output:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(elf,a.output)
    print(f"STM32 ARM link PASS TTC={a.ttc} isolation={a.isolation}; not flashed")
