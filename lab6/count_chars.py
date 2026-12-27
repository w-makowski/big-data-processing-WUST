import time
from pyspark.sql import SparkSession

spark = SparkSession.builder.appName("lab6-3-count").getOrCreate()
sc = spark.sparkContext

lines = sc.textFile("/app/data/strings")
print("Liczba stringów:", lines.count())
print("Liczba znaków:", lines.map(len).sum())

time.sleep(120)  # zad. 6.4: czas na obejrzenie Spark UI (localhost:4040)
spark.stop()
