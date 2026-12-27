import os
import random
import string
import sys

from pyflink.common import Encoder, Types
from pyflink.datastream import RuntimeExecutionMode, StreamExecutionEnvironment
from pyflink.datastream.connectors.file_system import FileSink

N = 1_000_000
PARALLELISM = 4
CHUNK = 10_000
CHUNKS = N // CHUNK
OUT = "/app/data/strings"
MIN_LEN = int(os.environ.get("STRING_MIN_LENGTH", 5))
MAX_LEN = int(os.environ.get("STRING_MAX_LENGTH", 20))


def main():
    if MIN_LEN > MAX_LEN:
        sys.exit("STRING_MIN_LENGTH musi być <= STRING_MAX_LENGTH")
    if os.path.isdir(OUT) and os.listdir(OUT):
        sys.exit(f"{OUT} nie jest pusty. Usuń go ręcznie (rm -rf data/strings) i uruchom ponownie.")

    base_seed = random.SystemRandom().getrandbits(64)

    def gen(index):
        rng = random.Random(f"{base_seed}-{index}")
        for _ in range(CHUNK):
            yield "".join(rng.choices(string.ascii_letters, k=rng.randint(MIN_LEN, MAX_LEN)))

    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_runtime_mode(RuntimeExecutionMode.BATCH)
    env.set_parallelism(PARALLELISM)

    ds = (env.from_collection(list(range(CHUNKS)), type_info=Types.INT())
          .rebalance()
          .flat_map(gen, output_type=Types.STRING()))

    ds.sink_to(FileSink.for_row_format(OUT, Encoder.simple_string_encoder()).build())
    env.execute("gen_strings")
    print(f"Zapisano {N} stringów o długości {MIN_LEN}-{MAX_LEN} do {OUT}")


if __name__ == "__main__":
    main()
