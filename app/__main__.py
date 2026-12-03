"""Start GENESIS:  python -m app"""

import os

import uvicorn

if __name__ == "__main__":
    # One process on purpose: the vault's log has a single writer.
    uvicorn.run("app.main:app", host=os.getenv("GENESIS_BIND", "127.0.0.1"), port=int(os.getenv("PORT", "8200")))
