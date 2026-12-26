"""What is shown on the screen, in characters that print.

Any text here may come from a server, from a package, or from a record that a stranger wrote. A line break would let it add a line of its
own, a terminal's codes would let it rub out one, and a mark of direction would let it turn one around. So whatever does not print is
shown by its number, as JSON writes it, and everything the installer says goes through here.
"""
import re


def tell(*lines, file=None):
    """Prints these, each on one line"""
    for line in lines:
        print(plain(line), file=file)


def plain(text):
    """The text with \\uXXXX for each character that does not print; the marks that turn the direction of writing are among those"""
    return "".join(c if c.isprintable() else numbered(c) for c in str(text))


def brief(text, most=300):
    """Somebody else's text inside a sentence of ours: not long, and with no run of spaces that would push its end to a line of its own"""
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text if len(text) <= most else text[:most] + "..."


def numbered(character):
    return re.sub("....", r"\\u\g<0>", character.encode("utf-16-be", "surrogatepass").hex())
