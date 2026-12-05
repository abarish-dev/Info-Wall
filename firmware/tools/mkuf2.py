"""App .bin -> UF2 for the MatrixPortal S3's TinyUF2 bootloader (family
ESP32-S3 0xc47e5767, base address 0, 256-byte payloads), same layout as
uf2conv.py -f 0xc47e5767 -b 0x0."""
import struct, sys
FAM = 0xC47E5767
src, dst = sys.argv[1], sys.argv[2]
data = open(src, 'rb').read()
data += b'\x00' * ((-len(data)) % 256)
n = len(data) // 256
out = bytearray()
for i in range(n):
    chunk = data[i*256:(i+1)*256]
    hdr = struct.pack('<IIIIIIII', 0x0A324655, 0x9E5D5157, 0x2000, i*256, 256, i, n, FAM)
    out += hdr + chunk + b'\x00' * (476 - 256) + struct.pack('<I', 0x0AB16F30)
open(dst, 'wb').write(out)
print(dst, n, 'blocks')
