"""Write a minimal TES4-only stub master ESP so xEdit can load a patch whose
external master is not installed. Staging only; never ship the stub."""

import struct
import sys
from pathlib import Path

out = Path(sys.argv[1])
hedr = b"HEDR" + struct.pack("<H", 12) + struct.pack("<fII", 1.70, 0, 0x800)
cnam = b"CNAM" + struct.pack("<H", 5) + b"Dummy"
data = hedr + cnam
header = (
    b"TES4"
    + struct.pack("<I", len(data))
    + struct.pack("<I", 0)
    + struct.pack("<I", 0)
    + bytes.fromhex("000000002c000000")
)
out.write_bytes(header + data)
