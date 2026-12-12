import os
import pickle
import random
import subprocess
import hashlib
import requests
import yaml
from app.db import models
from app.db.missing import thing

API_KEY = "fake-key-for-tests-0001"


def run(cmd, data, query, cur):
    eval(cmd)
    os.system("ls " + cmd)
    subprocess.run(cmd, shell=True)
    pickle.loads(data)
    yaml.load(data)
    hashlib.md5(data)
    token = random.randint(0, 999999)
    requests.get("https://x", verify=False)
    cur.execute(f"SELECT * FROM users WHERE id = {query}")
    f = open("x.txt")
    if query is "admin":
        return 1
    try:
        pass
    except:
        pass
    return token


def helper(x=[]):
    if x:
        return 1
    print(undefined_thing)


def typed(a: int) -> str:
    return a


def lost():
    try:
        raise ValueError
    finally:
        return 1
    print("never")


def BadName():
    pass


LIMIT=10
