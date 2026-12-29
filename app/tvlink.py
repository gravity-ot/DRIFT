"""On-demand H.264 browser playback. Each LAN session shares one bounded encoder."""

import cv2 as cv
import threading, subprocess, time, struct
from collections import deque

clock = time.perf_counter

PAGE = b"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>DRIFT | TV</title>
<style>html,body{margin:0;overflow:hidden;background:#000;color:#fff;font:16px system-ui}img,video{position:fixed;inset:0;width:100vw;height:100vh;object-fit:contain}#tools{position:fixed;bottom:4%;right:3%;background:#0d1219e6;padding:9px 14px;border-radius:12px}button{font:inherit;border:0;border-radius:7px;padding:10px 14px;margin-left:12px;background:#29333f;color:#fff}#fs{background:#6cebc1;color:#16181a}#status{font-size:14px}</style></head>
<body><video id="v" muted playsinline></video><img id="pic" style="display:none" alt="">
<div id="tools"><span id="status">Starting DRIFT...</span><button id="switch">Compatibility</button><button id="fs">Fullscreen</button></div>
<script>
var v=document.getElementById('v'),pic=document.getElementById('pic'),s=document.getElementById('status'),panel=document.getElementById('tools'),btn=document.getElementById('switch');
var jpeg=false,reader=null,timer,request,link=location.pathname,armed=false;
function reveal(){panel.style.display='block';clearTimeout(timer);timer=setTimeout(function(){panel.style.display='none'},5000)}
function fallback(){
 if(jpeg)return;jpeg=true;if(reader)reader.cancel();if(request)request.abort();
 v.pause();v.removeAttribute('src');v.load();v.style.display='none';pic.style.display='block';
 s.textContent='DRIFT / JPEG';btn.textContent='Retry H.264';var single=false;
 function refresh(){pic.src=link+'/frame?'+Date.now()}
 pic.onerror=function(){single=true;setTimeout(refresh,450)};
 pic.onload=function(){if(single)setTimeout(refresh,12)};
 pic.src=link+'/stream';
}
function begin(){
 var codec='video/mp4; codecs="avc1.42C028"';
 if(location.search.indexOf('jpeg')>=0 || !window.fetch || !window.MediaSource || !MediaSource.isTypeSupported(codec))return fallback();
 var ms=new MediaSource();v.src=URL.createObjectURL(ms);v.muted=true;
 v.onplaying=function(){armed=true;s.textContent='DRIFT / H.264';reveal()};
 v.onerror=fallback;
 ms.addEventListener('sourceopen',function(){
  if(jpeg)return;
  var buf;try{buf=ms.addSourceBuffer(codec)}catch(e){return fallback()}
  var reading=false;
  function pump(){
   if(jpeg||reading||buf.updating||!reader)return;
   if(buf.buffered.length){
    var end=buf.buffered.end(buf.buffered.length-1);
    var start=buf.buffered.start(0),gap=end-v.currentTime;
    if(v.currentTime<start-.02||gap>1.30){v.currentTime=Math.max(start,end-.24);v.playbackRate=1}
    else if(armed){
     var speed=gap>.44?1.035:gap < .14 ? .98 : 1;
     if(v.playbackRate!==speed)v.playbackRate=speed
    }
    if(v.paused&&end-start>=.20)v.play().catch(function(){s.textContent='Press Fullscreen to play'});
    if(v.currentTime-buf.buffered.start(0)>12){buf.remove(0,v.currentTime-4);return}
   }
   reading=true;reader.read().then(function(r){
    reading=false;if(jpeg)return;if(r.done)return fallback();
    try{buf.appendBuffer(r.value)}catch(e){fallback()}
   }).catch(fallback)
  }
  buf.addEventListener('updateend',pump);buf.addEventListener('error',fallback);
  if(window.AbortController)request=new AbortController();
  fetch(link+'/live.mp4',request?{signal:request.signal}:{}).then(function(r){
   if(!r.ok||!r.body||jpeg)return fallback();reader=r.body.getReader();pump()
  }).catch(fallback);
 },{once:true});
 setTimeout(function(){if(!armed)fallback()},5500);
 var last=-1,stalls=0;
 setInterval(function(){if(!jpeg&&armed&&!document.hidden){if(v.currentTime===last)stalls++;else stalls=0;last=v.currentTime;if(stalls>=4)fallback()}},1000)
}
btn.onclick=function(){if(jpeg)location.href=link;else fallback()};
document.getElementById('fs').onclick=function(){if(!jpeg)v.play();var d=document.documentElement,fn=d.requestFullscreen||d.webkitRequestFullscreen;if(fn)fn.call(d);panel.style.display='none'};
document.onclick=function(e){if(e.target==v||e.target==pic)reveal()};document.onkeydown=reveal;
try{begin()}catch(e){fallback()}
</script></body></html>"""


class VideoLink:
    def __init__(self, owner):
        self.owner = owner
        self.ready = threading.Event()
        self.cond = threading.Condition()
        self.ring = deque(maxlen=42)
        self.header = b""
        self.clients = 0
        self.number = 0
        self.cost = 0
        self.worker = None
        self.proc = None
        self.fault = ""
        self.generation = 0
        self.latest = None
        self.frames = 0
        self.actual = 0
        self.queue = deque(maxlen=6)
        self.mutex = threading.Lock()
        self.queue_ms = 0

    def submit(self, t, im):
        self.latest = im
        if self.clients:
            with self.mutex:
                self.queue.append((t, im))
        self.ready.set()

    def sample(self, now, prev):
        # Keep one completed frame in reserve across the independent Qt and
        # encoder clocks. Do not race a single "latest" slot at 30 Hz.
        with self.mutex:
            if not self.queue:
                return self.latest
            while len(self.queue) > 1 and self.queue[1][0] <= now - 0.032:
                self.queue.popleft()
            if self.queue[0][0] > now - 0.004 and prev is not None:
                return prev
            t, im = self.queue.popleft()
            self.queue_ms = (now - t) * 1000
            return im

    def serve(self, handler):
        with self.cond:
            if self.fault:
                return handler.send_error(503)
            self.clients += 1
            if not self.worker or not self.worker.is_alive():
                self.ring.clear()
                with self.mutex:
                    self.queue.clear()
                self.number = 0
                self.header = b""
                self.generation += 1
                self.worker = threading.Thread(target=self.encode, daemon=True)
                self.worker.start()
            generation = self.generation
        try:
            handler.response("video/mp4")
            sock = handler.wfile
            pos = None
            while not self.owner.stop.is_set():
                with self.cond:
                    if not self.cond.wait_for(
                        lambda: self.fault
                        or self.generation != generation
                        or (self.ring and (pos is None or self.number > pos)),
                        timeout=3,
                    ):
                        return
                    if self.fault or self.generation != generation:
                        return
                    prefix = b""
                    if pos is None:
                        pos = (self.number - 1) // 12 * 12
                        prefix = self.header
                    if self.ring[0][0] > pos:
                        return
                    packets = [chunk for i, chunk in self.ring if i >= pos]
                    pos = self.number
                if prefix:
                    sock.write(prefix)
                for chunk in packets:
                    sock.write(chunk)
        finally:
            with self.cond:
                self.clients -= 1

    def parse(self, p):
        prefix = bytearray()
        part = bytearray()
        while not self.owner.stop.is_set():
            head = p.stdout.read(8)
            if len(head) < 8:
                return
            size, kind = struct.unpack(">I4s", head)
            if size < 8 or size > 16000000:
                return
            data = p.stdout.read(size - 8)
            if len(data) != size - 8:
                return
            if kind in (b"ftyp", b"moov"):
                prefix += head + data
            elif kind in (b"moof", b"mdat"):
                part += head + data
                if kind == b"mdat":
                    with self.cond:
                        if not self.header:
                            self.header = bytes(prefix)
                        self.ring.append((self.number, bytes(part)))
                        self.number += 1
                        self.frames += 1
                        self.cond.notify_all()
                    part.clear()

    def encode(self):
        from media import spawn
        from broadcast import fit

        w = self.owner.width
        h = w * 9 // 16
        rate = "5000k" if w == 1280 else "8500k"
        args = [
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            f"{w}x{h}",
            "-framerate",
            "30",
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-threads",
            "3",
            "-profile:v",
            "baseline",
            "-level:v",
            "4.0",
            "-g",
            "12",
            "-keyint_min",
            "12",
            "-sc_threshold",
            "0",
            "-bf",
            "0",
            "-crf",
            "20",
            "-maxrate",
            rate,
            "-bufsize",
            rate,
            "-movflags",
            "empty_moov+default_base_moof+frag_every_frame",
            "-f",
            "mp4",
            "-flush_packets",
            "1",
            "pipe:1",
        ]
        p = None
        thread = None
        stamp = None
        try:
            self.proc = p = spawn(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            thread = threading.Thread(target=self.parse, args=(p,), daemon=True)
            thread.start()
            prev = None
            nextframe = clock() + 0.04
            no_client = clock()
            while not self.owner.stop.is_set():
                if self.clients:
                    no_client = clock()
                elif clock() - no_client > 0.75:
                    with self.cond:
                        if not self.clients:
                            self.worker = None
                            return
                if p.poll() is not None or not thread.is_alive():
                    raise RuntimeError("H.264 unavailable")
                im = self.latest
                if im is None:
                    self.owner.stop.wait(0.02)
                    nextframe = clock() + 0.04
                    continue
                if self.owner.stop.wait(max(0, nextframe - clock())):
                    break
                self.ready.clear()
                if self.latest is prev:
                    self.ready.wait(0.012)
                now = clock()
                nextframe = max(nextframe + 1 / 30, now + 0.021)
                im = self.sample(now, prev)
                if im is not prev:
                    yuv = cv.cvtColor(fit(im, w, h), cv.COLOR_BGR2YUV_I420)
                    prev = im
                    self.actual += 1
                p.stdin.write(memoryview(yuv))
                self.cost = 0.9 * self.cost + 0.1 * (clock() - now) * 1000
        except Exception:
            self.fault = "H.264 unavailable • JPEG fallback"
        finally:
            if p:
                if p.poll() is None:
                    p.kill()
                p.wait()
                if thread:
                    thread.join(0.6)
                if self.proc is p:
                    self.proc = None
            with self.cond:
                self.cond.notify_all()

    def close(self):
        self.generation += 1
        with self.cond:
            self.cond.notify_all()
        p = self.proc
        if p and p.poll() is None:
            p.kill()
        if self.worker:
            self.worker.join(1)
