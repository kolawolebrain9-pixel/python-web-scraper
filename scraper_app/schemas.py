"""Pydantic v2 request schemas for HarvestLab Web Scraper API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ScrapeMode = Literal["auto", "article", "custom"]


class ScrapeRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)
    mode: ScrapeMode = "auto"
    item_selector: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
    next_page_selector: str = ""
    auto_paginate: bool = False
    max_pages: int = Field(default=1, ge=1, le=50)
    delay_seconds: float = Field(default=0.4, ge=0.0, le=30.0)
    timeout: float = Field(default=15.0, ge=2.0, le=60.0)
    respect_robots: bool = True
    render_js: bool = False
    headers: dict[str, str] = Field(default_factory=dict)


class PresetCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    url: str = Field(..., min_length=4, max_length=2048)
    mode: ScrapeMode = "auto"
    item_selector: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
    next_page_selector: str = ""
    max_pages: int = Field(default=1, ge=1, le=50)
    delay_seconds: float = Field(default=0.4, ge=0.0, le=30.0)
    respect_robots: bool = True


class PickerRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)
    timeout: float = Field(default=15.0, ge=2.0, le=60.0)
