"""Create an RSA signing key for local development if one does not exist yet.

    python -m user_service.core.generate_dev_key /keys/jwt_private_key.pem

docker-compose runs this before starting the service, so a fresh checkout works without any key
material in the repository. Production keys are provisioned outside the service.
"""

import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)


def main(path: Path) -> None:
    if path.exists():
        return

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())

    path.parent.mkdir(parents=True, exist_ok=True)
    # Create the file readable by its owner only, before any key bytes are written to it.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(pem)
    print(f"Generated development JWT signing key at {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m user_service.core.generate_dev_key <path>")
    main(Path(sys.argv[1]))
