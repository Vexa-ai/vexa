- **A Discord bot keeps to the one language you allowed.** A Discord bot started or changed with
  `allowed_languages` of one language and no `language` now transcribes in that language, as the other
  bots do; before, it ignored the list and detected the language itself. With several allowed languages
  and none chosen, a Discord bot still detects the language and does not check it against the list.
