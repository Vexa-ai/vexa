# reading

Finding, sorting and counting, and the tables that make them fast. The rules are in [`core/sql/reading`](../../sql/reading/README.md).

- `conditions.py`: a condition gets the same answer from the database and from the API
- `ended_left_out.py`: lists leave out what has ended
- `find_facts.py`: a search by a record's newest fact reads that one, and keeps sight
- `find_keys_same.py`: the caller's own keys are the same set as the body before gave, for every caller and every value of gone
- `find_one_of.py`: a search for one of several values reads the index only, and finds the same
- `find_sorted.py`: a sorted search has the same records, order, ties and pages
- `find_where.py`: a filtered search has the same records, order and pages
- `indexes.py`: the tables for words and collections equal their rebuild after thousands of random writes
- `kind_probe.py`: naming the kinds of facts reads only those
- `last_facts.py`: the newest fact at the other end of a link is the right one
- `links.py`: links and rights are listed as the walls show them
- `links_of_a_record.py`: the links on a record's page are the newest the caller sees
- `many_records.py`: many records in one read get what each gets alone
- `order_index.py`: the index a sorted search reads fills itself, and equals what the records say
- `page.py`: a record's page and what stands around it are read as before, in fewer reads
- `prepared.py`: each table made from the truth is what the truth says, says so when it is not, and can be put right
- `run_items.py`: a queue item of the core's worker is found by kind and queue, and puts no words into the index
- `search.py`: words find exactly what a plain read finds, and nothing hidden
- `search_same.py`: the search table gives the same records in the same order as the old index, and its fill and writers agree
- `search_writers.py`: open writers of different records never wait for each other; twelve writers of one record leave its row as its rebuild
- `find_switch.py`: with find_reads_search_doc off and on, finds of every shape give the same rows; only the operator turns it, after the fill
- `sorted_ways.py`: a sorted list read from its front and one sorted whole (`sorted_whole.sql`) are the same, for every caller
- `sums.py`: a sum counts only what the group's own ledger holds and the caller sees
- `waiting_words.py`: a find beside records whose words are not written yet says what it says once they are, and does not split a long text
