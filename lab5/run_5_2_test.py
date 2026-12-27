from tasks import fetch_random_wiki_word

if __name__ == "__main__":
    n = 3
    result = fetch_random_wiki_word.delay(n)
    print(f"{n}-te słowo (indeksowane od 0) losowego artykułu: {result.get(timeout=30)}")
