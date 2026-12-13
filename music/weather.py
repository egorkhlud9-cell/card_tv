"""Small HDMI weather cache. Only the detached worker performs HTTP."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

FLAG=Path.home()/".config/zero-music/weather"


def get(url):
    from urllib.request import Request,urlopen
    with urlopen(Request(url,headers={"User-Agent":"ZeroMusic/3"}),timeout=4) as response:
        return json.loads(response.read(32768))


def forecast():
    geo=get("https://ipwho.is/?fields=success,city,latitude,longitude")
    if not geo.get("success"):
        raise ValueError("IP lookup unavailable")
    city=" ".join(geo["city"].split())[:40]
    lat,lon=float(geo["latitude"]),float(geo["longitude"])
    if not city or not (-90<=lat<=90 and -180<=lon<=180):
        raise ValueError("Invalid location")
    url=("https://api.open-meteo.com/v1/forecast?"
         f"latitude={lat:.1f}&longitude={lon:.1f}&current=temperature_2m,weather_code,is_day")
    info=get(url)["current"]
    temp=round(float(info["temperature_2m"]))
    if not -95<=temp<=70:
        raise ValueError("Invalid temperature")
    return [city,temp,int(info["weather_code"]),int(info["is_day"])]


class Widgets:
    def __init__(self,state):
        self.cache=state.parent/"weather.json"
        self.worker=None
        self.check=self.refresh=0
        self.value=None
        self.clock=""

    def update(self,data,now):
        if self.worker and self.worker.poll() is not None:
            self.worker=None
            self.check=0
        if now>=self.check:
            self.check=now+1
            self.clock=time.strftime("%H:%M")
            self.value=None
            if FLAG.exists():
                age=float("inf")
                try:
                    age=time.time()-self.cache.stat().st_mtime
                    value=json.loads(self.cache.read_text())
                    if 0<=age<5400 and len(value)==4 and isinstance(value[0],str) and all(isinstance(v,int) for v in value[1:]):
                        self.value=value
                    else:
                        age=float("inf")
                except (OSError,ValueError,TypeError,KeyError):
                    age=float("inf")
                if age>=1800 and now>=self.refresh and not self.worker and data.get("movie") not in ("Клип","Запуск видео","Загрузка видео"):
                    self.refresh=now+300
                    try:
                        self.worker=subprocess.Popen([sys.executable,"-B",__file__,str(self.cache)],stdin=subprocess.DEVNULL)
                    except OSError:
                        pass
        data.update(clock=self.clock,weather=self.value)


if __name__=="__main__":
    import signal
    signal.alarm(14)
    try:
        path=Path(sys.argv[1])
        tmp=path.with_suffix(f".{os.getpid()}")
        tmp.write_text(json.dumps(forecast()))
        tmp.replace(path)
    except Exception as exc:
        print("Weather unavailable",type(exc).__name__,flush=True)
