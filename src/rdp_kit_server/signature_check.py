"""Did our own release workflow sign this file? Not a part of the program: updates.signed starts it with the
Python of an environment of its own, which holds the packages of signature_check.txt and nothing else.

It reads one JSON object: the file's name and SHA-256, the repository and the workflow that have to be the
signer (updates.py's constants, never what the provenance says of itself) and PyPI's provenance. It writes one
line: "signed <SHA-256>", or "refused <why>", or "unknown <why>" when the question can't be answered.
argv[1] is a folder for Sigstore's list of trusted keys, so nothing of the user's is read or left behind.

That list is fetched anew each time (tuf-repo-cdn.sigstore.dev). Sigstore changes its keys now and then; each
list of keys is signed by the one before, and pypi-attestations' sigstore package brings the one it starts
from. So an old copy of this program finds the keys of today, a key that was withdrawn counts no more, and
without that list there is no answer: the one in the package would go stale without a word.
"""

import json
import sys
from pathlib import Path


def answer(given: dict, keys: Path) -> str:
    import platformdirs

    platformdirs.user_data_dir = lambda *_, **__: str(keys / "data")
    platformdirs.user_cache_dir = lambda *_, **__: str(keys / "cache")
    from pypi_attestations import AttestationError, Distribution, GitHubPublisher, Provenance
    from sigstore.errors import TUFError

    signer = GitHubPublisher(repository=given["repository"], workflow=given["workflow"])
    file = Distribution(name=given["file"], digest=given["sha256"])
    why = "there is no signature"
    try:
        for bundle in Provenance.model_validate(given["provenance"]).attestation_bundles:
            for attestation in bundle.attestations:
                try:
                    attestation.verify(signer, file)
                    return f"signed {file.digest}"
                except AttestationError as e:
                    why = str(e).removeprefix("Verification failed: ")
    except TUFError as e:
        why = str(e.__cause__ or "") or str(e) or type(e.__cause__ or e).__name__  # some of them say nothing
        return f"unknown Sigstore's list of trusted keys can't be had ({why})"
    except ValueError as e:  # no provenance as pypi-attestations knows it
        why = f"the provenance can't be read ({e})"
    return f"refused {why}"


if __name__ == "__main__":
    words = answer(json.loads(sys.stdin.buffer.read().decode("utf-8")), Path(sys.argv[1]))
    sys.stdout.buffer.write((" ".join(words.split()) + "\n").encode("utf-8"))
