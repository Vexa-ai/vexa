"""What shared/contracts/page takes and refuses, an install does too."""
import unittest

from installer.pages.address import strange_address
from installer.tests.notes import A_WORD, is_taken
from installer.to_nodes.check import refuse_misfit
from shared.contracts import examples


def takes(form): return lambda value: is_taken(lambda: refuse_misfit("page", form, value, A_WORD))


class TheContract(unittest.TestCase):
    def test_a_line_of_the_menu(self): examples.run("page", "installer", takes("menu_line"), "menu_line")

    def test_what_is_added_to_a_page(self): examples.run("page", "installer", takes("page_part"), "page_part")

    def test_where_an_address_may_lead(self): examples.run("page", "installer", lambda asks: {"stands": strange_address(asks["how"], asks["address"]) is None}, "address")


if __name__ == "__main__": unittest.main()
