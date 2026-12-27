from tasks import generate_random_number

if __name__ == "__main__":
    async_results = [generate_random_number.delay() for _ in range(100)]
    numbers = [result.get(timeout=30) for result in async_results]
    print(f"Wygenerowano {len(numbers)} liczb:")
    print(numbers)
