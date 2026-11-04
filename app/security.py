"""Senhas e tokens. Só biblioteca padrão e PyJWT, sem FastAPI."""
import base64, hashlib, hmac, os, time
import jwt

_N, _R, _P = 2**14, 8, 1

def hash_senha(senha: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(senha.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()

def verificar_senha(senha: str, guardado: str) -> bool:
    try:
        _, s, h = guardado.split("$")
        salt, esperado = base64.b64decode(s), base64.b64decode(h)
    except Exception:
        return False
    novo = hashlib.scrypt(senha.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return hmac.compare_digest(novo, esperado)

def _segredo() -> str:
    s = os.getenv("SECRET_KEY", "")
    if len(s) < 32:
        raise RuntimeError("Defina SECRET_KEY com pelo menos 32 caracteres.")
    return s

def criar_token(user_id: int, horas: int = 8) -> str:
    return jwt.encode({"sub": str(user_id), "exp": int(time.time()) + horas * 3600}, _segredo(), algorithm="HS256")

def ler_token(token: str) -> int | None:
    try:
        return int(jwt.decode(token, _segredo(), algorithms=["HS256"])["sub"])
    except Exception:
        return None
