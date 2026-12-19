# Derived from patchouliwxy/SCSP-Resource-Downloader V0.1.6 (GPL-3.0).
# https://github.com/patchouliwxy/SCSP-Resource-Downloader
# Selected functions retained; see SOURCE_NOTES.md.
import base64, hashlib, struct
MAX_DECODED = 256 * 1024 * 1024


class DownloadError(ValueError):
    pass


def varuint(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def real_name(info):
    material = (int(info["checksum"]).to_bytes(8, "big") + varuint(info["size"])
                + int(info["label_crc"]).to_bytes(8, "big"))
    return base64.b32encode(hashlib.md5(material).digest()).decode().rstrip("=")


def crypt(data, material):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    digest = hashlib.sha1(material).digest()
    operation = Cipher(algorithms.AES(digest[:16]), modes.CTR(digest[4:20])).decryptor()
    return operation.update(data) + operation.finalize()


def decompress(data):
    import lz4.frame
    decoder = lz4.frame.LZ4FrameDecompressor()
    result = decoder.decompress(data, max_length=MAX_DECODED + 1)
    if len(result) > MAX_DECODED or not decoder.eof or decoder.unused_data:
        raise DownloadError("Invalid or oversized LZ4 frame")
    return result


def decode_asset(entry, data):
    kind = entry["resource_type"]
    if kind in (0, 64):
        return data
    if kind == 1:
        if len(data) < 4:
            raise DownloadError("Truncated padded bundle")
        return data[4:]
    if kind == 65:
        return decompress(data)
    if kind == 66:
        material = struct.pack(">QQQ", entry["seed"], entry["label_crc"], entry["size"])
        return decompress(crypt(data, material))
    raise DownloadError(f"Unsupported resource type {kind}")
