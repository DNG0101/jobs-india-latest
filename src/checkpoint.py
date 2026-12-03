"""Persist only generated ledgers, without overwriting concurrent main edits."""
import subprocess


def checkpoint():
    subprocess.run(["git","add","--","data/"],check=True)
    status=subprocess.run(["git","diff","--cached","--quiet"]).returncode
    if status==1:
        subprocess.run(["git","-c","user.name=github-actions[bot]","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com","commit","-m","Checkpoint scraper runtime state"],check=True)
        subprocess.run(["git","push","origin","HEAD:main"],check=True)
    elif status:
        raise RuntimeError("Cannot inspect staged state")


if __name__=="__main__":
    checkpoint()
