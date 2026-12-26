# Wiki

Articles, one per subject, linked to each other, citing their sources, in categories, with talk and history.

- **Article**: a title, a lead (markdown), a hatnote (one line over the lead) and an infobox. It is About its subject's record when it has one.
- **Section**: a heading, text, order and depth (1 a section, 2 a part of the section before it). It is PartOf its Article, so it is seen with it and edited on its own. Its history is its revisions plus `edited` facts.
- **Category**: a name and a line. Articles are Within it.
- **WikiQuestion**: a question a call raised that no article answers yet, About the record it was raised in, a link that only those who may see that record see.
- **Links**: a `[[Title|id]]` in the text, plus a LinksTo link. "What links here" is the incoming LinksTo links.
- **Citations**: a `[n]` in the text, plus a Cites link to the source record, plus a `cite` fact: the number, what kind of source, its id (and where in it, for a call). The fact holds nothing the source says, since whoever reads the article reads its facts. The page names the sources from their own records, so a reader sees only those they may open.
- **Who sees it**: write_article, make_category and ask_wiki file what they make in **WikiRecords**, the Wiki's Collection, so whoever sees that collection sees every article, and its sections with it (PartOf).
- **Closed until opened**: after an install only the operator sees and changes that collection. Everyone else finds no article, and these three tools are refused and write nothing. To open the wiki, the operator gives a group `see` on the collection to read, and `change` to write.
- **One wiki for the whole brain**: there is no wiki per account. Everyone allowed `change` reads and edits the same one, can end any article in it, whoever wrote it, and can let others in. Open it only to people who may know the same things; where a brain serves people who may not, leave it closed.
- **Talk**: `talk` facts on the article; a new thread has a topic, a reply its reply_to. People add to it on the Talk tab.

The page is the Shell's article look: tabs Article, Talk and History; the hatnote and the lead as Text (links, red links
that make an Article, [n] to its source), Contents, the sections and References (Citations, #refs); beside them the Infobox
(the subject's kind and name, linked, and its logo) and "What links here".

Tools: write_article, about_record, add_section, edit_section, replace_in_section, edit_lead, set_hatnote, link_article, cite, make_category, add_category, pin_article, unpin_article, ask_wiki, answer_question, talk_about, search_wiki.

History is the core's revisions: an edited fact holds who, why, which section (its id; the heading stays on the Section) and the revision it was at.
