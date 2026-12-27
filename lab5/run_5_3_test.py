from tasks import save_word_to_poem

if __name__ == "__main__":
    test_words = ["to", "jest", "testowy", "zapis", "slow", "kolejna", "linia"]
    for word in test_words:
        save_word_to_poem.delay(word)
    print("Wysłano słowa testowe do zapisu - sprawdź plik data/poem.txt")
