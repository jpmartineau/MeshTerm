# SPDX-License-Identifier: Apache-2.0
"""The sender of an overheard channel packet, at record time and in the stored log.

A ``GRP_TXT`` packet names no sender on the wire, so it is stored with no origin, and the
first link of its relay path is lost to the evidence graph. MeshTerm holds the key of the
channel, so it can read the name that the sender wrote and resolve that name to one node
(refer to :mod:`~meshterm.services.channel_origin`). These tests hold the two ways in which
that happens, and the limit that both obey.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

from meshterm.core.channels import DEFAULT_PUBLIC_SECRET, channel_identity
from meshterm.core.models import Contact, Observation, utcnow
from meshterm.demo.traffic import grp_txt_body
from meshterm.persistence.repository import Repository
from meshterm.services.channel_origin import channel_origin, channel_sender_name
from meshterm.services.origin_backfill import backfill_origins
from meshterm.services.trace_runner import make_name_key_resolver

PUBLIC = ("Public", DEFAULT_PUBLIC_SECRET)
CHANNELS = [PUBLIC]
RIVER_KEY = "e95ea4e81cd7bf5600000000000000000000000000000000000000000000000a"
OTHER_KEY = "aa11bb22cc33dd4400000000000000000000000000000000000000000000000b"


def _resolver(*contacts: Contact):  # noqa: ANN202 - the resolver type is a callable alias
    """The app-wide name resolver over these contacts, with no stored names behind it."""
    return make_name_key_resolver(list(contacts), {})


def _contact(key: str, name: str, *, heard_ago: timedelta | None = None) -> Contact:
    """A contact that last used its name at ``heard_ago`` before now."""
    contact = Contact(public_key=key, name=name)
    contact.last_seen = utcnow() - (heard_ago if heard_ago is not None else timedelta(days=1))
    return contact


# -- reading the sender ----------------------------------------------------------------------


def test_the_name_comes_out_of_an_encrypted_public_packet() -> None:
    """The channel is encrypted, but MeshTerm has its key, so the sender names itself."""
    body = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: Quand on veux", utcnow())
    name = channel_sender_name(body["chan_hash"], body["cipher_mac"], body["crypted"], CHANNELS)
    assert name == "River Rat"


def test_a_channel_that_the_device_does_not_hold_gives_no_sender() -> None:
    """Without the key there is no plaintext, so there is no name and no origin."""
    body = grp_txt_body(bytes(range(16)), "River Rat: hello", utcnow())
    args = (body["chan_hash"], body["cipher_mac"], body["crypted"], CHANNELS)
    assert channel_sender_name(*args) is None
    assert channel_origin(*args, _resolver(_contact(RIVER_KEY, "River Rat"))) is None


def test_the_name_resolves_to_the_node_that_claims_it() -> None:
    """One contact has the name, so the packet gets that node as its origin, 12 hex wide."""
    body = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: hello", utcnow())
    got = channel_origin(
        body["chan_hash"],
        body["cipher_mac"],
        body["crypted"],
        CHANNELS,
        _resolver(_contact(RIVER_KEY, "River Rat"), _contact(OTHER_KEY, "Smog")),
    )
    assert got == "e95ea4e81cd7"


def test_a_name_that_two_live_keys_use_gives_no_origin() -> None:
    """A name is a claim that each holder of the channel secret can write.

    Two keys used this name inside the overlap window, so MeshTerm cannot say which one
    sent the packet. A guess here would put a false link into the evidence graph, and the
    route graph would then draw it as a fact.
    """
    body = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: hello", utcnow())
    recent = timedelta(hours=1)
    got = channel_origin(
        body["chan_hash"],
        body["cipher_mac"],
        body["crypted"],
        CHANNELS,
        _resolver(
            _contact(RIVER_KEY, "River Rat", heard_ago=recent),
            _contact(OTHER_KEY, "River Rat", heard_ago=recent),
        ),
    )
    assert got is None


def test_a_message_with_no_name_prefix_gives_no_origin() -> None:
    """Nothing on the wire says who sent it, so nothing is invented."""
    body = grp_txt_body(DEFAULT_PUBLIC_SECRET, "no prefix at all", utcnow())
    args = (body["chan_hash"], body["cipher_mac"], body["crypted"], CHANNELS)
    assert channel_sender_name(*args) is None
    assert channel_origin(*args, _resolver(_contact(RIVER_KEY, "River Rat"))) is None


# -- the backfill over the stored log ---------------------------------------------------------


def _heard(repo: Repository, run: int, body: dict, path: str | None, when) -> None:  # noqa: ANN001
    """Store one overheard packet, as the recorder stored it before it knew the sender."""
    repo.record_observation(
        run, Observation(node=None, kind="packet", path=path, snr=1.0, observed_at=when, raw=body)
    )


def test_the_backfill_gives_the_stored_packets_their_sender(tmp_path: Path) -> None:
    """Each copy of one message is stamped, and the second run does no work.

    A packet from a sender that MeshTerm cannot place keeps no origin, and a row with no
    stored path at all is never read. (The recorder stores a packet that we heard with no
    relays with an empty path, not with none: refer to
    :func:`test_a_packet_heard_with_no_relays_gets_its_sender_too`.)
    """
    repo = Repository(tmp_path / "origins.db")
    run = repo.start_run("monitor", {}, None)
    now = utcnow()
    sent = now - timedelta(seconds=5)

    hers = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: Quand on veux", sent)
    _heard(repo, run, hers, "966750,dadada", now)
    _heard(repo, run, hers, "966750,cc4487", now + timedelta(seconds=1))
    stranger = grp_txt_body(DEFAULT_PUBLIC_SECRET, "Nobody: hello", sent)
    _heard(repo, run, stranger, "966750", now)
    direct = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: direct", sent + timedelta(seconds=1))
    _heard(repo, run, direct, None, now)

    # The two copies of one message share a ciphertext, so one group holds both of them,
    # and the backfill decrypts that message one time. The packet with no path is not here.
    groups = repo.channel_packets_without_origin()
    assert sorted(len(ids) for *_rest, ids in groups) == [1, 2]

    cid = channel_identity(*PUBLIC)
    channels = {cid: PUBLIC}
    key_of = _resolver(_contact(RIVER_KEY, "River Rat"))
    assert asyncio.run(backfill_origins(repo, channels, key_of)) == 2

    origins = {(p.origin, tuple(p.hops)) for p in repo.packet_paths()}
    assert origins == {
        ("e95ea4e81cd7", ("966750", "dadada")),
        ("e95ea4e81cd7", ("966750", "cc4487")),
        (None, ("966750",)),  # a sender that MeshTerm cannot place keeps no origin
    }
    # Only the packets of the sender that no name resolves are still waiting.
    assert [len(ids) for *_rest, ids in repo.channel_packets_without_origin()] == [1]

    # The channel is done: a second start does not decrypt the log again.
    assert repo.origin_backfill_done() == {cid}
    assert asyncio.run(backfill_origins(repo, channels, key_of)) == 0
    repo.close()


def test_the_backfill_never_writes_over_an_origin_that_the_device_gave(tmp_path: Path) -> None:
    """An advert names its own originator. That origin is the word of the device, and it stays."""
    repo = Repository(tmp_path / "origins.db")
    run = repo.start_run("monitor", {}, None)
    body = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: hello", utcnow())
    repo.record_observation(
        run,
        Observation(
            node="aa11bb22cc33",
            kind="packet",
            path="966750",
            snr=1.0,
            observed_at=utcnow(),
            raw=body,
        ),
    )
    channels = {channel_identity(*PUBLIC): PUBLIC}
    key_of = _resolver(_contact(RIVER_KEY, "River Rat"))
    assert asyncio.run(backfill_origins(repo, channels, key_of)) == 0
    assert [p.origin for p in repo.packet_paths()] == ["aa11bb22cc33"]
    repo.close()


def test_a_packet_heard_with_no_relays_gets_its_sender_too(tmp_path: Path) -> None:
    """The backfill stamps a zero-hop packet, the same as the recorder does at record time.

    The recorder stores such a packet with an empty path. Its origin is the strongest link
    that the evidence graph gets: we heard the sender itself, with nothing between.
    """
    repo = Repository(tmp_path / "origins.db")
    run = repo.start_run("monitor", {}, None)
    body = grp_txt_body(DEFAULT_PUBLIC_SECRET, "River Rat: right here", utcnow())
    _heard(repo, run, body, "", utcnow())

    channels = {channel_identity(*PUBLIC): PUBLIC}
    key_of = _resolver(_contact(RIVER_KEY, "River Rat"))
    assert asyncio.run(backfill_origins(repo, channels, key_of)) == 1
    assert [(p.origin, p.hops) for p in repo.packet_paths()] == [("e95ea4e81cd7", [])]
    repo.close()


def _turns_of_the_loop(tmp_path: Path, monkeypatch, limit: float) -> int:  # noqa: ANN001
    """Run the backfill over six messages, and count the turns that another task got.

    Args:
        tmp_path: The directory for the database.
        monkeypatch: The pytest fixture.
        limit: The value of ``_TURN_S`` for the run, in seconds.
    """
    import meshterm.services.origin_backfill as backfill

    monkeypatch.setattr(backfill, "_TURN_S", limit)
    repo = Repository(tmp_path / f"turns-{limit}.db")
    run = repo.start_run("monitor", {}, None)
    now = utcnow()
    for n in range(6):
        body = grp_txt_body(DEFAULT_PUBLIC_SECRET, f"River Rat: line {n}", now)
        _heard(repo, run, body, "966750", now)
    channels = {channel_identity(*PUBLIC): PUBLIC}
    key_of = _resolver(_contact(RIVER_KEY, "River Rat"))

    async def scenario() -> int:
        turns = 0

        async def other() -> None:
            nonlocal turns
            while True:
                turns += 1
                await asyncio.sleep(0)

        task = asyncio.ensure_future(other())
        assert await backfill_origins(repo, channels, key_of) == 6
        task.cancel()
        return turns

    try:
        return asyncio.run(scenario())
    finally:
        repo.close()


def test_the_backfill_gives_the_loop_a_turn_by_time_and_not_by_count(
    tmp_path: Path,
    monkeypatch,  # noqa: ANN001
) -> None:
    """A part of the work ends when its time is up, however few messages it read.

    Parts of 200 messages took 0.3 s to 0.5 s each on the PicoCalc, and a key waited 0.9 s.
    With a limit of zero, each message ends a turn, so the loop gets a turn for each of the
    six messages. With a limit that never comes, the loop gets only the turn that ends the
    one part of the log.
    """
    assert _turns_of_the_loop(tmp_path, monkeypatch, 0.0) >= 6
    assert _turns_of_the_loop(tmp_path, monkeypatch, 3600.0) <= 2


def test_the_backfill_reads_a_large_log_in_parts(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """The log is read in small parts of its id range, and no row falls between two parts.

    One query and one write over a whole log stopped the event loop for seconds. The copies
    of one message can fall into two parts. Each copy still gets its sender.
    """
    import meshterm.services.origin_backfill as backfill

    monkeypatch.setattr(backfill, "_ROWS", 2)
    repo = Repository(tmp_path / "origins.db")
    run = repo.start_run("monitor", {}, None)
    now = utcnow()
    for n in range(3):
        body = grp_txt_body(DEFAULT_PUBLIC_SECRET, f"River Rat: copy {n}", now)
        # Three copies of each message, so that the parts of two rows cut across them.
        for hop in ("966750", "dadada", "cc4487"):
            _heard(repo, run, body, hop, now)
    reads: list[tuple[int, int | None]] = []
    read = repo.channel_packets_without_origin

    def counted(*, after_id: int = 0, through_id: int | None = None):  # noqa: ANN202
        reads.append((after_id, through_id))
        return read(after_id=after_id, through_id=through_id)

    monkeypatch.setattr(repo, "channel_packets_without_origin", counted)

    channels = {channel_identity(*PUBLIC): PUBLIC}
    key_of = _resolver(_contact(RIVER_KEY, "River Rat"))
    assert asyncio.run(backfill_origins(repo, channels, key_of)) == 9
    assert {p.origin for p in repo.packet_paths()} == {"e95ea4e81cd7"}
    assert reads == [(0, 2), (2, 4), (4, 6), (6, 8), (8, 10)]
    repo.close()
