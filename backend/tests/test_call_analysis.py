from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from call_analysis import without_key_moments
from report_generator import _clean_md, generate_report_html


@pytest.mark.parametrize("heading", [
    "**5. Key moments**", "5. Key moments", "## 5. Key moments",
    "**5. Momentos principais**", "### **5. Momentos principais**",
])
def test_retired_section_removed_without_losing_conclusion_or_inline_timestamps(heading):
    analysis = "**1. Results**\nRevenue grew. [12:34]\n\n**4. AI Conclusion**\nConfident. [01:12:35]"
    assert without_key_moments(analysis + "\n\n" + heading + "\nLegacy list") == analysis


def test_unrelated_section_five_and_regular_body_text_are_preserved():
    analysis = "**4. AI Conclusion**\nThere were 5. Key moments in the discussion.\n**5. Strategic outlook**\nMore detail."
    assert without_key_moments(analysis) == analysis


def test_saved_call_export_omits_legacy_section_and_retains_timestamps():
    text = "**4. AI Conclusion**\n**Confident.** Revenue grew. [12:34]\n\n**5. Key moments**\nOld marker list"
    report = generate_report_html({"metadata": {"empresa": "Example", "tipo": "Earnings Call"}, "analise_completa": text}, locale="en")
    assert "Key moments" not in report and "Old marker list" not in report
    assert "Confident." in report and "[12:34]" in report


def test_hour_timestamp_is_a_single_badge():
    html = _clean_md("- **Guidance:** Demand remains strong. [01:12:35]")
    assert "[01:12:35]</span>" in html


def test_agent_file_notice_is_hidden_from_users():
    analysis = "**1. What explains the results**\n- Revenue grew 15.3%."
    notice = "Saved the analysis to [PNVL3_3T_2026_analysis.md](/workspace/outputs/PNVL3_3T_2026_analysis.md).\n\n"
    assert without_key_moments(notice + analysis) == analysis


def test_archive_page_quote_and_summary_are_not_sent_to_the_model():
    from call_analysis import transcript_for_model
    page = ("Micron Technology, Inc. (MU)\nNASDAQ: MU · Real-Time Price · USD\nFull Chart\nWatchlist\n806.37\n-53.44 (-6.22%)\n"
            "At close:\nDec 18, 2026, 4:00 PM EST\n→ View all transcripts\nEarnings Call: Q1 2027\nDec 17, 2026\nSlides\n"
            "Earnings release\nPlay Audio\nDownload Transcript\nSummary\nFY27 margins are expected to remain near 87%.\n"
            "Satya Kumar\nCorporate VP of Investor Relations\nGood afternoon.")
    text = transcript_for_model(page)
    assert text.startswith("Micron Technology, Inc. (MU)\nEarnings Call: Q1 2027\nDec 17, 2026\nSatya Kumar")
    assert "806.37" not in text and "87%" not in text and "At close" not in text


def test_previous_period_and_sources_order():
    from call_analysis import call_sources, previous_period
    assert previous_period("2027", "1T") == ("2026", "4T")
    assert previous_period("2026", "Q3") == ("2026", "2T")
    assert previous_period("x", "1T") is None
    sources = call_sources("this release", "", "last call")
    assert sources.index("this release") < sources.index("last call")
    assert "includes the guidance" not in sources and call_sources() == ""


def test_call_highlights_read_the_new_themes_section():
    from asset_page import call_highlights
    text = ("**O trimestre em resumo**\nReceita recorde.\n\n**1. Os temas da call**\n"
            "- **Os preços seguem subindo, mas o custo das fábricas novas segura a margem.** Murphy disse que...\n"
            "- **Contratos longos dão visibilidade.** A gestão disse...\n\n**2. Guidance e alocação de capital**\nTabela.\n\n"
            "**4. Conclusão da IA**\nTom predominante: **confiante**.")
    found = call_highlights({"analise_completa": text})
    assert found["tone"] == "confiante" and len(found["points"]) == 2


def test_call_prompt_has_no_risk_section():
    from agents.prompt_builder import PromptBuilder
    pt = PromptBuilder().build_call_prompt("Apple", "1T/2026")
    en = PromptBuilder().build_call_prompt("Apple", "1T/2026", locale="en")
    assert "Riscos e perguntas" not in pt and "Risks and open questions" not in en
    for prompt, titles in ((pt, ("**3. O que conferir", "**4. Conclusão da IA**")), (en, ("**3. What to check", "**4. AI Conclusion**"))):
        assert all(title in prompt for title in titles) and "**5." not in prompt
