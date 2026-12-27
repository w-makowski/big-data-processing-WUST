import os
import re
import sys

from pyflink.common import Encoder, Types, WatermarkStrategy
from pyflink.datastream import RuntimeExecutionMode, StreamExecutionEnvironment
from pyflink.datastream.connectors.file_system import FileSink, FileSource, StreamFormat

IN = "/app/data/books/pg100.txt"
OUT = "/app/data/wordcount"


def main():
    if os.path.isdir(OUT) and os.listdir(OUT):
        sys.exit(f"{OUT} nie jest pusty. Usuń go ręcznie (rm -rf data/wordcount) i uruchom ponownie.")

    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_runtime_mode(RuntimeExecutionMode.BATCH)
    env.set_parallelism(4)

    ds = env.from_source(
        source=FileSource.for_record_stream_format(StreamFormat.text_line_format(), IN)
                         .process_static_file_set().build(),
        watermark_strategy=WatermarkStrategy.for_monotonous_timestamps(),
        source_name="book_source",
    )

    counts = (ds
              # słowa = ciągi liter (z apostrofem w środku, np. "don't"), małymi literami
              .flat_map(lambda line: re.findall(r"[a-z]+(?:'[a-z]+)*", line.lower()),
                        output_type=Types.STRING())
              .map(lambda w: (w, 1), output_type=Types.TUPLE([Types.STRING(), Types.INT()]))
              .key_by(lambda t: t[0])
              .reduce(lambda a, b: (a[0], a[1] + b[1]))
              .map(lambda t: f"{t[0]},{t[1]}", output_type=Types.STRING()))

    counts.sink_to(FileSink.for_row_format(OUT, Encoder.simple_string_encoder()).build())
    env.execute("wordcount")


if __name__ == "__main__":
    main()
