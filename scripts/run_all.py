"""Lance les trois générateurs dans l'ordre. Point d'entrée du service « generator »."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

for script in ("generate_mongodb.py", "generate_redis.py", "generate_postgresql.py"):
    print(f"==> {script}", flush=True)
    result = subprocess.run([sys.executable, str(HERE / script)])
    if result.returncode != 0:
        sys.exit(result.returncode)
print("Jeux de données prêts dans /data (mongodb, redis, postgresql).")
