import random
from pyspark.sql import SparkSession

N = 10_000_000
PARTS = 10
BASE_SEED = random.SystemRandom().getrandbits(64)  # losowane RAZ, na driverze


def gen(index, _):
    # własny generator na partycję: ziarno = ziarno bazowe + indeks partycji
    rng = random.Random(f"{BASE_SEED}-{index}")
    for _ in range(N // PARTS):
        yield rng.random()


spark = SparkSession.builder.appName("lab6-2").getOrCreate()
sc = spark.sparkContext

nums = sc.parallelize(list(range(PARTS)), PARTS).mapPartitionsWithIndex(gen)
stats = nums.stats()
print("Liczba:", stats.count(), "Średnia:", stats.mean(), "Min:", stats.min(), "Max:", stats.max())

spark.stop()
