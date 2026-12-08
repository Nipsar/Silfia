"""Windows per-user DPAPI storage. No plaintext key on disk."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path

class DATA_BLOB(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]

def _dpapi(data, decrypt=False):
    if os.name != 'nt':
        raise OSError('Защищённое сохранение доступно только в Windows.')
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    ptr = ctypes.POINTER(DATA_BLOB)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    inp = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = DATA_BLOB()
    if decrypt:
        fn = crypt.CryptUnprotectData
        fn.argtypes = [ptr, ctypes.c_void_p, ptr, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ptr]
        args = (ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out))
    else:
        fn = crypt.CryptProtectData
        fn.argtypes = [ptr, wintypes.LPCWSTR, ptr, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ptr]
        args = (ctypes.byref(inp), 'Sylphia Groq API', None, None, None, 1, ctypes.byref(out))
    fn.restype = wintypes.BOOL
    if not fn(*args):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))

def load_key(path):
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        return ''
    return _dpapi(data, True).decode('utf-8')

def save_key(path, key):
    path = Path(path)
    encrypted = _dpapi(key.encode('utf-8'))
    tmp = path.with_suffix('.tmp')
    try:
        tmp.write_bytes(encrypted)
        os.replace(tmp, path)
    finally:
        if tmp.exists(): tmp.unlink()

def delete_key(path):
    Path(path).unlink(missing_ok=True)
