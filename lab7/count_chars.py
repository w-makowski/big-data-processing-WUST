# Zadanie 7.3 (część 2): wczytuje /app/data/strings i liczy linie oraz znaki
from pyflink.common import Types, WatermarkStrategy
from pyflink.datastream import RuntimeExecutionMode, StreamExecutionEnvironment
from pyflink.datastream.connectors.file_system import FileSource, StreamFormat

IN = "/app/data/strings"


def main():
    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_runtime_mode(RuntimeExecutionMode.BATCH)  # w BATCH reduce zwraca tylko wynik końcowy
    env.set_parallelism(4)

    ds = env.from_source(
        source=FileSource.for_record_stream_format(StreamFormat.text_line_format(), IN)
                         .process_static_file_set().build(),
        watermark_strategy=WatermarkStrategy.for_monotonous_timestamps(),
        source_name="strings_source",
    )

    # (klucz stały, liczba znaków, liczba linii)
    total = (ds.map(lambda s: (1, len(s), 1),
                    output_type=Types.TUPLE([Types.INT(), Types.LONG(), Types.LONG()]))
               .key_by(lambda t: t[0])
               .reduce(lambda a, b: (a[0], a[1] + b[1], a[2] + b[2])))

    # execute_and_collect odsyła wynik do klienta, więc zobaczymy go w terminalu
    with total.execute_and_collect("count_chars") as results:
        for r in results:
            print(f"Liczba stringów: {r[2]}")
            print(f"Liczba znaków:   {r[1]}")


if __name__ == "__main__":
    main()
