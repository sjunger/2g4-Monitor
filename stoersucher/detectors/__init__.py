"""Detektoren und Klassifizierer. Import registriert die eingebauten Detektoren."""

from .base import (Classifier, Detector, DetectorContext, Event, EventUpdate, Guess, classifier_names,
                   create_classifier, create_detector, detector_names, register_classifier, register_detector,
                   set_next_event_id)
from .threshold import ThresholdDetector
from .funkvideo import FunkvideoClassifier  # noqa: E402,F401  (registriert „funkvideo“)

__all__ = [
    "Classifier", "Detector", "DetectorContext", "Event", "EventUpdate", "Guess", "ThresholdDetector",
    "classifier_names", "create_classifier", "create_detector", "detector_names",
    "register_classifier", "register_detector", "set_next_event_id",
]
