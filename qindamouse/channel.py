"""Process and thread coordination for one physical configuration channel."""
from contextlib import contextmanager
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import threading
import time


def channel_id(path) -> str:
    """Sibling HID collections share one USB parent and one protocol mutex."""
    device=(Path('/sys/class/hidraw')/Path(os.fsdecode(path)).name/'device').resolve()
    for parent in (device,*device.parents):
        if (parent/'idVendor').is_file() and (parent/'idProduct').is_file():return str(parent)
    return str(device) if device.exists() else os.fsdecode(path)


class Channel:
    def __init__(self,key):
        self.key=key;self.lock=threading.RLock();self.depth=0;self.fd=None

    @contextmanager
    def transaction(self,timeout):
        if not self.lock.acquire(timeout=timeout):raise TimeoutError('configuration channel is busy')
        try:
            if not self.depth:
                runtime=Path(os.environ.get('XDG_RUNTIME_DIR') or
                             Path(tempfile.gettempdir())/f'qindamouse-runtime-{os.getuid()}')
                folder=runtime/'qindamouse'/'channel-locks'
                for part in (runtime,runtime/'qindamouse',folder):
                    part.mkdir(mode=0o700,exist_ok=True)
                    info=part.lstat()
                    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o022:
                        raise PermissionError('configuration lock directory is not private')
                name=hashlib.sha256(self.key.encode()).hexdigest()+'.lock'
                fd=os.open(folder/name,os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW,0o600)
                try:
                    info=os.fstat(fd)
                    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():
                        raise PermissionError('invalid configuration lock file')
                    deadline=time.monotonic()+timeout
                    while True:
                        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                        except OSError as exc:
                            if exc.errno not in (errno.EAGAIN,errno.EACCES):raise
                            if time.monotonic()>=deadline:raise TimeoutError('configuration channel is busy')
                            time.sleep(.01)
                    self.fd=fd
                except BaseException:
                    os.close(fd);raise
            self.depth+=1
            try:yield
            finally:
                self.depth-=1
                if not self.depth:
                    try:fcntl.flock(self.fd,fcntl.LOCK_UN)
                    finally:os.close(self.fd);self.fd=None
        finally:self.lock.release()


_channels={}

def for_path(path):
    key=channel_id(path)
    return _channels.setdefault(key,Channel(key))
