import os
import random
import sys

from pyflink.common import Encoder, Types
from pyflink.datastream import RuntimeExecutionMode, StreamExecutionEnvironment
from pyflink.datastream.connectors.file_system import FileSink

N = 10_000_000
PARALLELISM = 4
CHUNK = 10_000
CHUNKS = N // CHUNK
OUT = "/app/data/doubles"


def main():
    if os.path.isdir(OUT) and os.listdir(OUT):
        sys.exit(f"{OUT} nie jest pusty. Usuń go ręcznie (rm -rf data/doubles) i uruchom ponownie.")

    base_seed = random.SystemRandom().getrandbits(64)

    def gen(index):
        rng = random.Random(f"{base_seed}-{index}")
        for _ in range(CHUNK):
            yield rng.random()

    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_runtime_mode(RuntimeExecutionMode.BATCH)
    env.set_parallelism(PARALLELISM)

    ds = (env.from_collection(list(range(CHUNKS)), type_info=Types.INT())
          .rebalance()
          .flat_map(gen, output_type=Types.DOUBLE()))

    ds.sink_to(FileSink.for_row_format(OUT, Encoder.simple_string_encoder()).build())
    env.execute("gen_doubles")


if __name__ == "__main__":
    main()
