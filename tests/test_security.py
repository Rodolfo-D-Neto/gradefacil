import os, unittest
os.environ["SECRET_KEY"] = "x" * 40
from app.security import hash_senha, verificar_senha, criar_token, ler_token
import jwt, time

class TestSecurity(unittest.TestCase):
    def test_senha(self):
        h = hash_senha("senha-forte-123")
        self.assertTrue(verificar_senha("senha-forte-123", h))
        self.assertFalse(verificar_senha("outra", h))
        self.assertNotEqual(h, hash_senha("senha-forte-123"))  # salt único
        self.assertFalse(verificar_senha("x", "lixo"))
    def test_token(self):
        self.assertEqual(ler_token(criar_token(7)), 7)
        self.assertIsNone(ler_token("invalido"))
        expirado = jwt.encode({"sub": "7", "exp": int(time.time()) - 5}, "x" * 40, algorithm="HS256")
        self.assertIsNone(ler_token(expirado))
        falso = jwt.encode({"sub": "7", "exp": int(time.time()) + 99}, "y" * 40, algorithm="HS256")
        self.assertIsNone(ler_token(falso))
if __name__ == "__main__":
    unittest.main()
