"""Length trailers allow a reverse traversal without an in-memory offset table."""
from .errors import ResourceLimitError
import json
import struct
from tempfile import TemporaryFile

LENGTH = struct.Struct("<Q")


class ReverseBatch:
    def __init__(self):
        self.file = TemporaryFile()
        self.count = 0

    def append(self, item):
        data = json.dumps(item,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()
        if self.file.tell()+len(data)+LENGTH.size > 128*1024**2:
            raise ResourceLimitError("Projected records exceed the 128 MiB spool limit")
        self.file.write(data)
        self.file.write(LENGTH.pack(len(data)))
        self.count += 1

    def __len__(self):
        return self.count

    def __iter__(self):
        end = self.file.seek(0,2)
        while end:
            self.file.seek(end-LENGTH.size)
            size, = LENGTH.unpack(self.file.read(LENGTH.size))
            end -= size+LENGTH.size
            self.file.seek(end)
            yield json.loads(self.file.read(size))

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.file.close()
