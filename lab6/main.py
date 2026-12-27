from pyspark.sql import SparkSession

spark = SparkSession.builder.appName("lab6-1").getOrCreate()
sc = spark.sparkContext

print("Wersja Sparka:", spark.version)
print("Suma 1..1000:", sc.parallelize(range(1, 1001), 3).sum())

spark.stop()
