"""Test utility functions — pure functions, no network needed."""
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestEsc:
    def test_html_tags_escaped(self, mock_external_deps):
        from utils import esc
        assert esc('<script>alert("xss")</script>') == '&lt;script&gt;alert("xss")&lt;/script&gt;'

    def test_ampersand_escaped(self, mock_external_deps):
        from utils import esc
        assert esc('a & b') == 'a &amp; b'

    def test_none_returns_empty(self, mock_external_deps):
        from utils import esc
        assert esc(None) == ''

    def test_numbers_passed_through(self, mock_external_deps):
        from utils import esc
        assert esc(42) == '42'


class TestCleanText:
    def test_whitespace_normalized(self, mock_external_deps):
        from utils import clean_text
        assert clean_text('  hello   world  ') == 'hello world'

    def test_tatweel_removed(self, mock_external_deps):
        from utils import clean_text
        assert clean_text('نص ـ عربي') == 'نص عربي'

    def test_none_returns_empty(self, mock_external_deps):
        from utils import clean_text
        assert clean_text(None) == ''


class TestContainsKeyword:
    def test_matches_arabic_keywords(self, mock_external_deps):
        from utils import contains_keyword
        assert contains_keyword('تعلن الشركة عن توزيعات أرباح')
        assert contains_keyword('استحواذ على شركة جديدة')
        assert contains_keyword('تعيين رئيس مجلس إدارة جديد')

    def test_no_match_plain_text(self, mock_external_deps):
        from utils import contains_keyword
        assert not contains_keyword('أخبار عادية لا تحتوي كلمات مفتاحية')

    def test_none_safe(self, mock_external_deps):
        from utils import contains_keyword
        assert not contains_keyword(None)


class TestNormalizeDigits:
    def test_arabic_to_western(self, mock_external_deps):
        from utils import normalize_digits_ar
        assert normalize_digits_ar('٢٠٢٤/٠٥/٢٠') == '2024/05/20'

    def test_mixed_unchanged(self, mock_external_deps):
        from utils import normalize_digits_ar
        assert normalize_digits_ar('2024-05-20') == '2024-05-20'


class TestToFloat:
    def test_float_unchanged(self, mock_external_deps):
        from utils import to_float
        assert to_float(3.14) == 3.14

    def test_int_converted(self, mock_external_deps):
        from utils import to_float
        assert to_float(42) == 42.0

    def test_string_parsed(self, mock_external_deps):
        from utils import to_float
        assert to_float('3.14') == 3.14

    def test_comma_separated(self, mock_external_deps):
        from utils import to_float
        assert to_float('1,234.56') == 1234.56

    def test_none_returns_none(self, mock_external_deps):
        from utils import to_float
        assert to_float(None) is None

    def test_garbage_returns_none(self, mock_external_deps):
        from utils import to_float
        assert to_float('not_a_number') is None


class TestClamp:
    def test_in_range(self, mock_external_deps):
        from utils import clamp
        assert clamp(5, 1, 10) == 5

    def test_below_min(self, mock_external_deps):
        from utils import clamp
        assert clamp(0, 1, 10) == 1

    def test_above_max(self, mock_external_deps):
        from utils import clamp
        assert clamp(15, 1, 10) == 10


class TestFmt:
    def test_fmt1(self, mock_external_deps):
        from utils import fmt1
        assert fmt1(3.14159) == '3.1'

    def test_fmt2(self, mock_external_deps):
        from utils import fmt2
        assert fmt2(3.14159) == '3.14'

    def test_fmt1_none(self, mock_external_deps):
        from utils import fmt1
        assert fmt1(None) == 'N/A'


class TestNowEg:
    def test_returns_datetime(self, mock_external_deps):
        from utils import now_eg
        from datetime import datetime
        result = now_eg()
        assert isinstance(result, datetime)
