import re

from converter import file_name, to_markdown
from fakes import article


def convert(html):
    return to_markdown(article(body=html))


def test_code_block_keeps_its_lines_and_spaces():
    markdown = convert("<pre>if x:<br>    # note\n\n\n    run()</pre>")
    assert "```\nif x:\n    # note\n\n\n    run()\n```" in markdown


def test_images_are_kept_even_in_table_cells():
    markdown = convert(
        '<p><img src="/a b.png" alt="Logo"></p>'
        '<table><tr><td>1</td><td><img src="https://x.com/2.png"></td></tr></table>'
    )
    assert "![Logo](https://support.optisigns.com/a%20b.png)" in markdown
    assert "![](https://x.com/2.png)" in markdown


def test_iframe_and_video_become_links():
    markdown = convert(
        '<iframe src="//www.youtube.com/embed/abc" title="Demo"></iframe>'
        '<video><source src="https://x.com/clip.mp4"></video>'
    )
    assert "[Demo](https://www.youtube.com/embed/abc)" in markdown
    assert "[Video](https://x.com/clip.mp4)" in markdown


def test_relative_link_is_kept():
    assert "[guide](/hc/en-us/articles/5)" in convert('<a href="/hc/en-us/articles/5">guide</a>')


def test_anchor_points_to_the_slug_of_its_heading():
    markdown = convert(
        '<p><a href="#h_2">Jump</a> <a href="#gone">Dead</a></p>'
        '<h2 id="h_1">Set up: Wi-Fi</h2><h2 id="h_2">Set up: Wi-Fi</h2>'
    )
    # The second heading with the same text gets "-1", as on GitHub.
    assert "[Jump](#set-up-wi-fi-1) Dead" in markdown


def test_single_column_table_becomes_a_blockquote():
    markdown = convert("<table><tr><td>NOTE</td></tr><tr><td>Be careful</td></tr></table>")
    assert "> NOTE" in markdown
    assert "> Be careful" in markdown
    assert "|" not in markdown


def test_one_h1_and_one_article_url():
    markdown = convert("<h1>Section</h1><p>Text</p>")
    assert re.findall(r"^# .*", markdown, re.M) == ["# My Title"]
    assert "## Section" in markdown
    assert re.findall(r"^Article URL: .*", markdown, re.M) == [
        "Article URL: https://support.optisigns.com/hc/en-us/articles/1-My-Title"
    ]


def test_split_bold_leaves_no_stray_asterisks_outside_code():
    markdown = convert(
        "<p><strong>Step 2</strong><span><strong>:</strong></span> Go</p><pre>a****b</pre>"
    )
    assert "**Step 2:** Go" in markdown
    assert "```\na****b\n```" in markdown


def test_promo_sentence_is_removed():
    markdown = convert(
        '<p>OptiSigns is the leader in <a href="https://x.com">digital signage software</a>. '
        "Need help?</p>"
    )
    assert "leader" not in markdown
    assert "Need help?" in markdown


def test_related_articles_list_goes_but_later_content_stays():
    markdown = convert(
        "<p>Before</p><hr><h2>Related Articles</h2>"
        '<ul><li><a href="/other">Other article</a></li></ul>'
        "<h2>FAQ</h2><p>After</p>"
    )
    assert "Related" not in markdown and "Other article" not in markdown
    assert markdown.endswith("Before\n\n## FAQ\n\nAfter\n")


def test_same_input_gives_the_same_output():
    html = '<h2 id="a">A</h2><p><a href="#a">x</a><b>b</b></p><table><tr><td>1</td></tr></table>'
    assert convert(html) == convert(html)


def test_file_name_is_the_id_and_slug_without_unsafe_characters():
    page = {"html_url": "https://x.com/articles/12-How-to-%26-Why-"}
    assert file_name(page) == "12-How-to-26-Why-.md"
