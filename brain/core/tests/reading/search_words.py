"""Search finds the records holding every word asked, case and punctuation aside, newest first; no words, no answer; at most 500 (decision 2).
  1 one word, two words, a word in another case or with punctuation: exactly the records that hold them all
  2 a word nobody wrote, an empty query, only punctuation: nothing
  3 lim: 0 gives nothing, a huge lim gives at most 500, lim 5 the newest five
  4 an edit is found by its new words and no longer by the old ones"""
from lib import *

w = World("reading_search_words"); C = Checks()
ME = w.person(400, J({"kind": "Person", "name": "searcher"}))
texts = ["Apple tart, warm", "apple pie", "cherry pie", "apple cherry crumble", "plain water"]
rec = [new(w, ME, {"kind": "Note", "text": t}) for t in texts]
search = lambda q, lim=50: [r[0] for r in w.run(ME, "SELECT x::text FROM core_search(%s, %s) x", (q, lim))]

C.add("1 one word: every record holding it", set(search("apple")) == {rec[0], rec[1], rec[3]})
C.add("1 two words: only the records holding both", set(search("apple pie")) == {rec[1]})
C.add("1 case and punctuation aside", set(search("APPLE, tart!")) == {rec[0]})
C.add("1 newest first", search("pie") == [rec[2], rec[1]])
C.add("2 a word nobody wrote: nothing", search("zzunwritten") == [])
C.add("2 an empty query and only punctuation: nothing", search("") == [] and search(" ,.! ") == [])

many = [new(w, ME, {"kind": "Note", "text": "grape %d" % i}) for i in range(520)]
C.add("3 lim 0: nothing", search("grape", 0) == [])
C.add("3 a huge lim: at most 500", len(search("grape", 100000)) == 500)
C.add("3 lim 5: the newest five", search("grape", 5) == many[::-1][:5])

w.must(ME, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note", "text": "quince"}), rec[4]))
C.add("4 an edit is found by its new words", search("quince") == [rec[4]])
C.add("4 and no longer by the old ones", search("water") == [])

finish("reading_search_words", C, "search finds exactly the records holding every word")
