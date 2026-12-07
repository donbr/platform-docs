"""Offline tests for Qdrant collection vector validation and hidden-file filtering."""
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from qdrant_client.models import Distance, VectorParams

SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)


def _client_with(vectors):
    return Mock(
        collection_exists=Mock(return_value=True),
        get_collection=Mock(
            return_value=SimpleNamespace(
                config=SimpleNamespace(params=SimpleNamespace(vectors=vectors))
            )
        ),
    )


@pytest.mark.parametrize(
    "module_name,dim,embed_attr",
    [
        ("upload_to_qdrant", 1536, "get_embeddings"),
        ("upload_to_qdrant_fastembed", 384, "get_fastembed_embeddings"),
    ],
)
class TestUploaderValidation:
    def test_matching_collection_passes(self, module_name, dim, embed_attr):
        uploader = importlib.import_module(module_name)
        client = _client_with(VectorParams(size=dim, distance=Distance.COSINE))

        uploader.create_collection(client, "test-col")

        client.create_collection.assert_not_called()

    @pytest.mark.parametrize(
        "bad_vectors",
        [
            VectorParams(size=999, distance=Distance.COSINE),
            VectorParams(size=1536, distance=Distance.DOT),
            VectorParams(size=384, distance=Distance.DOT),
            {"named": VectorParams(size=1536, distance=Distance.COSINE)},
            None,
        ],
    )
    def test_incompatible_collection_raises(self, module_name, dim, embed_attr, bad_vectors):
        uploader = importlib.import_module(module_name)
        client = _client_with(bad_vectors)

        with pytest.raises(ValueError, match="Collection"):
            uploader.create_collection(client, "test-col")

        client.create_collection.assert_not_called()

    @pytest.mark.parametrize("dry_run", [True, False])
    def test_main_validates_before_embeddings(self, monkeypatch, module_name, dim, embed_attr, dry_run):
        uploader = importlib.import_module(module_name)
        client = _client_with(VectorParams(size=dim, distance=Distance.COSINE))
        monkeypatch.setattr(uploader, "init_qdrant_client", lambda: client)

        def _embed():
            client.get_collection.assert_called()
            return object()

        embed = Mock(side_effect=_embed)
        monkeypatch.setattr(uploader, embed_attr, embed)
        monkeypatch.setattr(uploader, "load_documents", Mock(return_value=[]))
        monkeypatch.setattr(sys, "argv", ["upload"] + (["--dry-run"] if dry_run else []))

        uploader.main()

        client.get_collection.assert_called()
        if dry_run:
            embed.assert_not_called()
        else:
            embed.assert_called_once()

    def test_mismatch_stops_before_embeddings(self, monkeypatch, module_name, dim, embed_attr):
        uploader = importlib.import_module(module_name)
        wrong_dim = 384 if dim == 1536 else 1536
        client = _client_with(VectorParams(size=wrong_dim, distance=Distance.COSINE))
        monkeypatch.setattr(uploader, "init_qdrant_client", lambda: client)
        embed = Mock()
        monkeypatch.setattr(uploader, embed_attr, embed)
        monkeypatch.setattr(sys, "argv", ["upload", "--dry-run"])

        with pytest.raises(SystemExit):
            uploader.main()

        embed.assert_not_called()

    def test_hidden_dirs_and_files_filtered(self, tmp_path, module_name, dim, embed_attr):
        uploader = importlib.import_module(module_name)
        for name in ["Source", ".hidden"]:
            directory = tmp_path / name
            directory.mkdir()
            (directory / "0000_Title.json").write_text(
                json.dumps({"content": "hello", "content_length": 5})
            )
            (directory / ".content-hashes.json").write_text("not a document")
            (directory / "manifest.json").write_text("{}")

        manifest = {"results": {"Source": {"page_count": 1}, ".hidden": {"page_count": 1}}}
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))

        docs = uploader.load_documents(tmp_path)

        assert len(docs) == 1
        assert docs[0].metadata["source_name"] == "Source"

    def test_create_payload_index_registers_source_name_keyword(self, module_name, dim, embed_attr):
        from qdrant_client.models import PayloadSchemaType

        uploader = importlib.import_module(module_name)
        client = Mock()

        uploader.create_payload_index(client, "test-col")

        client.create_payload_index.assert_called_once_with(
            collection_name="test-col",
            field_name="metadata.source_name",
            field_schema=PayloadSchemaType.KEYWORD,
        )
