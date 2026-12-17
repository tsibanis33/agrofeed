from datetime import date

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TALLY_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./tally.db"
    # DEMO_MODE=1 is the online demo: fresh data on every start and a reset banner.
    demo_mode: bool = Field(False, validation_alias=AliasChoices("DEMO_MODE", "TALLY_DEMO_MODE"))
    seed: int = 20261215
    # the data date: "today" for the books, the bank and myDATA
    as_of: date = date(2026, 12, 15)
    start: date = date(2025, 7, 1)
    # The company shown in the header and in the data. Coined by default; set your own for a call.
    company_name: str = "Λιβαδόρα Ζωοτροφές Α.Ε."
    company_name_en: str = "Livadora Feeds S.A."
    company_afm: str = "099812345"
    company_city: str = "Λάρισα"
    default_lang: str = "el"

    # matching tolerances
    bank_date_window_days: int = 7
    amount_tolerance: float = 0.01
    fee_withheld_max: float = 30.0  # a receipt short by up to this much is "the bank kept a fee"
    cash_limit: float = 500.0  # payments at or above this must go through a bank

    # overview: time by hand vs automated (minutes) at this company's volume; replace with your own figures
    minutes_bank_line: float = 3.0  # find the ERP receipt or payment for one bank line and tick it
    minutes_mydata_doc: float = 1.5  # compare one document between the books and the myDATA list
    minutes_unmatched: float = 10.0  # chase one difference (same by hand or with the evidence on screen)
    minutes_vat_month: float = 360.0  # prepare and cross-check one monthly VAT return
    minutes_glance: float = 0.1  # look over a line matched by the system


settings = Settings()
