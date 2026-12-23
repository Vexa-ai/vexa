- **Dashboard: a meeting link with a broken `%` escape no longer breaks the join form (#2011).** Pasting a
  Teams link cut off on copy, or any link whose passcode holds a stray `%`, made the form fail. It now
  reads such links as leniently as the server does.
