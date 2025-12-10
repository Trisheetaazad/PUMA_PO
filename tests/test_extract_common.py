import os
import sys
import re

# Ensure repository root is on sys.path so tests can import project modules
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from extract_common import extract_common_fields


class FakePage:
    def __init__(self, tables):
        self._tables = tables

    def extract_tables(self):
        return self._tables


class FakePDF:
    def __init__(self, pages):
        self.pages = pages


def test_example_table():
    example_table = [
        ['P/O NUMBER', None, None, '113070'],
        ['ISSUE DATE', None, None, '08/14/2024'],
        ['REVISION DATE', None, None, '08/26/2024'],
        ['REVISION', None, None, '4'],
        [None, 'SHIP TO:', 'ULD-C6', ''],
        [None, None, None, ''],
        [None, '', '', None],
        [None, 'UNITED LEGWEAR DISTRIBUTION\n36855 W. 4th St.\nBeaumont, CA 922232648 US\nFax:\nTel: 9095436300', None, None]
    ]

    pdf = FakePDF([FakePage([example_table])])
    fields = extract_common_fields(text="", pdf=pdf)

    assert fields['po_number'] == '113070'
    assert fields['issue_date'] == '08/14/2024'
    assert fields['ship_to_code'] == 'ULD-C6'
    # address should start from the street number and not include Fax/Tel lines
    assert '36855' in fields['ship_to_address']
    assert 'Fax' not in fields['ship_to_address']


def test_po_on_left_and_right():
    # Variant: PO appears at leftmost column while ISSUE DATE is on same row
    table = [
        ['P/O NUMBER', '113071', 'ISSUE DATE', '09/01/2024'],
        ['SHIP TO:', 'ABC-1', None, None]
    ]
    pdf = FakePDF([FakePage([table])])
    fields = extract_common_fields(text="", pdf=pdf)

    assert fields['po_number'] == '113071'
    assert fields['issue_date'] == '09/01/2024'
    assert fields['ship_to_code'] == 'ABC-1'


def test_maker_and_agent_extraction():
    # Maker example where code is inline
    table1 = [
        ['MAKER: 1374'],
        ['MANAMI FASHIONS LTD.\nKABIRPUR, ASHULIA, SAVAR, DHAKA-1349.\nDHAKA 1349 BD\nTel: 01988307795\nFax:']
    ]

    # Agent example: code inline and multi-line name/address below
    table2 = [
        ['AGENT: PACIFICW'],
        ['PACIFIC WAVE INC\n39 WEST 37TH STREET, SUITE #10A\nNEW YORK NY 10018 US\nTel: 2126341851\nFax:']
    ]

    pdf = FakePDF([FakePage([table1]), FakePage([table2])])
    fields = extract_common_fields(text="", pdf=pdf)

    assert fields['supplier_no'] == '1374'
    assert fields['agent_code'] == 'PACIFICW'
    assert fields['agent'] == 'PACIFIC WAVE INC'
    assert '39 WEST 37TH STREET' in fields['agent_address']


def test_seller_extraction():
    table = [
        ['SELLER: 1696'],
        ['HONGKONG MAYSUM TRADING CO., LIMITED\nUNIT 1406A, 14/F, THE BELGIAN BANK BUILDING\nNOS. 721-725 NATHAN ROAD KL\nHONGKONG KL 999077 HK\nTel:\nFax:']
    ]
    pdf = FakePDF([FakePage([table])])
    fields = extract_common_fields(text="", pdf=pdf)

    assert fields['seller_code'] == '1696'
    assert 'HONGKONG MAYSUM' in fields['seller']
    assert 'UNIT 1406A' in fields['seller_address']


def test_exfty_table_extraction():
    table = [
        ['EX-FTY', 'ETD', 'ETA', 'CUSTOMER', None, None, 'TERMS', 'SHIPPING TERMS', None, None, 'SEASON', None, None, 'SHIPPING PORT', None, 'PORT OF ENTRY', None, 'REF NO'],
        ['', '', '', '', None, None, '', '', None, None, '', None, None, '', None, '', None, ''],
        ['10/25/2024', '10/30/2024', '12/15/2024', 'STOCK', None, None, 'LC', 'FOB', None, None, 'SPRING - 2025', None, None, 'CHITTAGONG', None, 'LOS ANGELES', None, '113070-\n16867BFF'],
    ]
    pdf = FakePDF([FakePage([table])])
    fields = extract_common_fields(text="", pdf=pdf)

    assert fields['ex_fty'] == '10/25/2024'
    assert fields['etd'] == '10/30/2024'
    assert fields['eta'] == '12/15/2024'
    assert fields['customer'] == 'STOCK'
    assert fields['terms'] == 'LC'
    assert fields['shipping_terms'] == 'FOB'
    assert fields['season'] == 'SPRING - 2025'
    assert fields['shipping_port'] == 'CHITTAGONG'
    assert fields['port_of_entry'] == 'LOS ANGELES'
    assert '113070' in fields['ref_no']


def test_currency_and_po_summary_extraction():
    # currency in plain text
    text = "Some header\nCurrency: USD\nOther"

    table = [
        [None, None, None, None, None, None, None, None, 'PO Summary', None, None, None, None, None, None, None, None, None, None],
        ['STYLE', 'LABEL', 'COLOR', 'COLOR', 'DESCRIPTION', 'DIM', 'SIZE', 'RETAIL', None, 'MSRP', 'UPC/EAN', 'CUSTOMER', 'ITEMNO', 'INNER', 'CASE', 'CTNo', 'TOTAL', 'UNIT', 'TOTAL'],
        ['', '', 'CODE', 'NAME', '', '', '', 'PRICE', None, 'PRICE', '', 'SKU', '', 'PACK', 'PACK', '', 'QTY', 'COST', 'COST'],
        [None, 'GFFBW', '001', 'BLACK', 'ESSENTIAL\nBASICS WOVEN\nSHORT', '9BIGB', 'L', '$.00', None, '$30.00', '888822089829', '', '2615200', '1', '12', '2', '24', '', ''],
        [None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, '6', '72', '', '']
    ]

    pdf = FakePDF([FakePage([table])])
    fields = extract_common_fields(text=text, pdf=pdf)

    assert fields['currency'] == 'USD'
    assert fields['po_summary_lines'] is not None
    assert fields['total_ctn'] == '6'
    assert fields['total_qty'] == '72'
