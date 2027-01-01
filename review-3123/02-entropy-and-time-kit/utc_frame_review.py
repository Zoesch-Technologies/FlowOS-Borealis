"""Pure signed-time wire-format building block, not a server or clock authority.
No socket, clock sampling, persistent key, pin provisioning or trust activation.
The caller must establish the timestamp, uncertainty and signer independently.
"""
import struct
DOMAIN=b"FLOWOS-UTC-V1"+b"\x00"*3
def unsigned_body(request:bytes, epoch_ms:int, uncertainty_ms:int)->bytes:
    if len(request)!=48 or request[:16]!=DOMAIN or request[16:]==bytes(32):
        raise ValueError('invalid request')
    if type(epoch_ms) is not int or not 1<=epoch_ms<=253402300799999:
        raise ValueError('invalid timestamp')
    if type(uncertainty_ms) is not int or not 1<=uncertainty_ms<=10000:
        raise ValueError('invalid uncertainty')
    return request+struct.pack('>QI',epoch_ms,uncertainty_ms)
def attach_signature(body:bytes, der_signature:bytes)->bytes:
    if len(body)!=60 or not 8<=len(der_signature)<=72:
        raise ValueError('invalid body or DER signature length')
    return body+bytes([len(der_signature)])+der_signature
