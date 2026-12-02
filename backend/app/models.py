from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Kind = Literal["pharmacy", "doctor", "urgent_care", "hospital"]
ACTIONS = ("rank", "match_pharmacy", "summarize", "notify")


def clean(text: str) -> str:
    return " ".join(text.split()).lower()


class Workflow(BaseModel):
    id: str = ""
    item: str = Field("primary care visit", min_length=1, max_length=120)
    kind: Kind | Literal[""] = ""  # empty means any
    insurance: str = Field("", max_length=120)  # a plan name; empty means show everyone
    fill_drug: str = Field("atorvastatin 20 mg", min_length=1, max_length=120)
    max_price: float = Field(150.0, ge=0, le=100_000, allow_inf_nan=False)
    lat: float = Field(40.7128, ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(-74.0060, ge=-180, le=180, allow_inf_nan=False)
    radius_miles: float = Field(10.0, gt=0, le=500, allow_inf_nan=False)
    actions: list[str] = Field(default_factory=lambda: list(ACTIONS), max_length=len(ACTIONS))

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, v):
        return clean(v).replace(" ", "_") if isinstance(v, str) else v

    @field_validator("item", "insurance", "fill_drug", mode="before")
    @classmethod
    def _strip(cls, v):
        return " ".join(v.split()) if isinstance(v, str) else v

    @model_validator(mode="after")
    def _actions(self):
        unknown = [a for a in self.actions if a not in ACTIONS]
        if unknown:
            raise ValueError(f"unknown action: {unknown[0]}")
        if len(set(self.actions)) != len(self.actions):
            raise ValueError("each action may appear once")
        if "match_pharmacy" in self.actions and ("rank" not in self.actions or self.actions.index("rank") > self.actions.index("match_pharmacy")):
            raise ValueError("match_pharmacy needs rank to run first")
        return self


class Place(BaseModel):
    name: str = Field(min_length=1)
    kind: Kind
    address: str
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    item: str = Field(min_length=1)
    price: float = Field(ge=0, allow_inf_nan=False)
    accepts: list[str]
    source: str
    as_of: str


class RankedPlace(Place):
    miles: float
    score: float


class Pair(BaseModel):
    place: str
    pharmacy: str
    shared_plans: list[str]
    drug_price: float
    miles: float


class RunResult(BaseModel):
    run_id: str
    fired: bool
    steps: list[dict]
    top: list[RankedPlace]
    pairs: list[Pair]
    summary: str
