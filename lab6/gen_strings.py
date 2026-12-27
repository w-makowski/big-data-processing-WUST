import os
import random
import string
import time
from pyspark.sql import SparkSession

N = 1_000_000
PARTS = 10
MIN_LEN = int(os.environ.get("STRING_MIN_LENGTH", 5))
MAX_LEN = int(os.environ.get("STRING_MAX_LENGTH", 20))
BASE_SEED = random.SystemRandom().getrandbits(64)


def gen(index, _):
    rng = random.Random(f"{BASE_SEED}-{index}")
    for _ in range(N // PARTS):
        yield "".join(rng.choices(string.ascii_letters, k=rng.randint(MIN_LEN, MAX_LEN)))


spark = SparkSession.builder.appName("lab6-3-gen").getOrCreate()
sc = spark.sparkContext

strings = sc.parallelize(list(range(PARTS)), PARTS).mapPartitionsWithIndex(gen)
spark.createDataFrame(strings.map(lambda s: (s,)), "value string") \
    .write.mode("overwrite").text("/app/data/strings")
print("Zapisano", N, "stringów o długości", MIN_LEN, "-", MAX_LEN)

time.sleep(120)  # zad. 6.4: czas na obejrzenie Spark UI (localhost:4040)
spark.stop()
