# reading

Every way to read a brain: find records, open one, count them, follow what changes.

## How it works

The truth is in the three tables of [`records/`](../records/README.md). Reading them from the start for every list would be slow,
so the database keeps prepared tables beside them.

```
a question ──> prepared tables ──> candidates ──> the access check, one by one ──> the answer
```

A prepared table is never the truth. It can be thrown away and made again, and it never decides who sees what.

For example, search finds ten notes with a word, the caller may see seven, and seven come back.

## The tree

```
reading/
  README.md               this page
                          what can be asked
  find.sql                which records fit
  conditions.sql          how to say which ones, such as "due before Friday"
  one-record.sql          one record, or several, whole
  links.sql               the links of a record, in one order
  neighbours.sql          one step from a record to the next
  rights-on.sql           who may see or change a record
  count.sql               how many, and how much together
  changes.sql             what is new since last time
                          what makes it fast
  heads.sql               the head of each record: its kind, size and time; the switch of the fill for older records
  prepared.sql            the tables made from the truth, and the questions all of them answer
  index-words.sql         words, for search
  index-fields.sql        fields, for sorting
  index-collections.sql   the rights that sit on a collection
```
