- **A segment's last text is the one stored.** A segment whose text changed while its earlier text was being
  written from the live store to the database was dropped from the live store unsaved, and the stored transcript
  kept the earlier, often draft, text. The new text now stays and is stored on the next pass.
