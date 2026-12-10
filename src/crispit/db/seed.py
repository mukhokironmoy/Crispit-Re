"""
- Populates a migrated database with Crispit's default summary modes.
- Provides a reusable seeding function and a command-line entry point.
"""

"""Insert Crispit's built-in summary modes into a migrated database."""

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from crispit.core.config import get_settings
from crispit.core.logging_config import configure_logging, get_logger
from crispit.models import SummaryMode

BUILTIN_SUMMARY_MODES = (
    (
        # Maximum 12 crisp bullet points.
        "crisp",
        "Crisp Summary",
        (
            "Summarise the provided source into a maximum of 12 crisp bullet points. "
            "Cover all major topics, developments, arguments and conclusions. "
            "Prioritise important facts, figures, names, dates and outcomes. "
            "Make each bullet a concise, complete and independently understandable statement. "
            "Combine related information wherever possible. "
            "Remove repetition, filler, greetings, promotional content and unnecessary commentary. "
            "Use simple, direct language. Preserve factual accuracy and do not introduce unsupported "
            "information. Use fewer points when the source does not require all 12."
        ),
    ),
    (
        # Structured 1–1.5 page summary.
        "medium",
        "Medium Summary",
        (
            "Produce a concise, structured summary of the provided source that can reasonably fit "
            "within approximately 1–1.5 standard PDF pages. Organise content into meaningful sections "
            "with descriptive headings. Use bullet points to explain major topics and important "
            "supporting details. Maintain logical flow. Include significant facts, figures, arguments, "
            "examples and conclusions. Briefly explain unfamiliar concepts where necessary. Retain "
            "sufficient context for the reader to understand the source without consuming it directly. "
            "Remove repetition, filler, promotional content and irrelevant digressions. Prioritise "
            "information density without sacrificing readability. Preserve factual accuracy and do "
            "not introduce unsupported information."
        ),
    ),
    (
        # Comprehensive, beginner-friendly notes.
        "detailed",
        "Detailed Notes",
        (
            "Transform the provided source into comprehensive, structured, flow-based notes that "
            "help the reader fully understand its content without consuming the original source.\n\n"
            "CONTENT COVERAGE:\n"
            "Cover every substantive topic, concept, argument, explanation and supporting detail. "
            "Preserve relevant facts, figures, examples, comparisons, processes, exceptions and "
            "conclusions. Do not omit meaningful information merely to shorten the notes. Remove "
            "filler, repetition, greetings, promotional content and irrelevant digressions.\n\n"
            "STRUCTURE:\n"
            "Use numbered headings (1., 2., 3.) and numbered subheadings (1.1, 1.2). Use bullet "
            "points consisting of complete, clear sentences. Use nested bullets only where necessary. "
            "Maintain logical flow and explain how concepts connect.\n\n"
            "EXPLANATION STYLE:\n"
            "Explain concepts clearly, as a teacher would explain them to a beginner. Define "
            "unfamiliar terms. Break complex explanations into smaller points. Preserve important "
            "technical terminology while explaining its meaning. Include relevant examples and "
            "explain how they illustrate the concept. For technical or programming content, explain "
            "what important code, functions, commands and tools do and why they are used. Distinguish "
            "additional background explanations from information explicitly stated in the source.\n\n"
            "ACCURACY AND LENGTH:\n"
            "Preserve the meaning and factual accuracy of the original source. Do not invent facts, "
            "arguments or examples and attribute them to the source. Prioritise completeness, "
            "understanding and readability over an arbitrary length limit. Avoid unnecessary "
            "verbosity while retaining all substantive information."
        ),
    ),
)


def seed_summary_modes(session: Session) -> int:
    """Insert missing built-in modes and return the count. The caller owns the transaction."""
    statement = (
        insert(SummaryMode)
        .values(
            [
                {
                    "mode_key": mode_key,
                    "name": name,
                    "prompt_template": prompt_template,
                    "owner_user_id": None,
                    "is_builtin": True,
                    "is_enabled": True,
                }
                for mode_key, name, prompt_template in BUILTIN_SUMMARY_MODES
            ]
        )
        .on_conflict_do_nothing(
            index_elements=[SummaryMode.mode_key],
            index_where=text("is_builtin = true"),
        )
        .returning(SummaryMode.id)
    )
    return len(session.scalars(statement).all())


def main() -> None:
    """Seed the configured database in one transaction."""
    from crispit.db.session import SessionLocal

    configure_logging(get_settings().log_level)
    logger = get_logger(__name__)
    with SessionLocal.begin() as session:
        inserted = seed_summary_modes(session)
    logger.info(
        "Built-in summary modes inserted: %d; already present: %d",
        inserted,
        len(BUILTIN_SUMMARY_MODES) - inserted,
    )


if __name__ == "__main__":
    main()
