"""
Stabilisation audit (2026-10-21), Phase 4: visual explanations.

Found with the real model (tools/check_visuals.py), TCP vs UDP comparison:
grounding removed "connection setup" and "no connection setup" (the answer
says "sets up a connection" and "without a connection") and "runs on IP"
("both run on top of IP"), so the drawing lost the main difference; and
"uses port numbers" stood under TCP, under UDP and in the middle.

- an -s ending and two words written as one ("sets up" / "setup") are the
  same word for grounding
- a point on both sides is drawn once, as shared; a negated point ("no
  connection setup") is the opposite of its plain form, not the same point
"""

import diagram
import visuals

TCP_UDP = ("TCP sets up a connection with a handshake, retransmits lost segments and delivers data in order. "
           "UDP sends datagrams without a connection, does not retransmit lost data and has a smaller header. "
           "Both use port numbers and both run on top of IP. Web pages use TCP; video calls often use UDP.")

DRAFT = {
    "left": {"name": "TCP", "points": ["connection setup", "retransmits lost segments", "delivers in order",
                                       "uses port numbers", "runs on IP"]},
    "right": {"name": "UDP", "points": ["no connection setup", "does not retransmit lost data", "smaller header",
                                        "uses port numbers", "runs on IP"]},
    "shared": ["both use port numbers", "both run on top of IP"],
}


def test_inflected_and_compound_words_are_grounded():
    stems = diagram._answer_stems(TCP_UDP)
    for label in ["connection setup", "no connection setup", "runs on IP"]:
        assert diagram._supported(label, stems) >= diagram.GROUNDING_THRESHOLD, label


def test_labels_the_answer_does_not_support_are_still_removed():
    stems = diagram._answer_stems(TCP_UDP)
    for label in ["flow control window", "congestion avoidance", "encrypts every packet"]:
        assert diagram._supported(label, stems) < diagram.GROUNDING_THRESHOLD, label


def test_a_comparison_keeps_its_differences_and_draws_shared_points_once():
    visual, notes = visuals.ground("comparison", DRAFT, TCP_UDP)

    assert notes["removed"] == []
    assert visual["left"]["points"] == ["connection setup", "retransmits lost segments", "delivers in order"]
    assert visual["right"]["points"] == ["no connection setup", "does not retransmit lost data", "smaller header"]
    assert visual["shared"] == ["both use port numbers", "both run on top of IP"]


def test_a_point_on_both_sides_becomes_shared():
    draft = {"left": {"name": "TCP", "points": ["uses port numbers", "retransmits lost segments"]},
             "right": {"name": "UDP", "points": ["uses port numbers", "smaller header"]},
             "shared": []}

    visual, _ = visuals.ground("comparison", draft, TCP_UDP)

    assert visual["shared"] == ["uses port numbers"]
    assert visual["left"]["points"] == ["retransmits lost segments"]
    assert visual["right"]["points"] == ["smaller header"]
