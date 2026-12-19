# Local data

Dataset files in this directory are ignored by Git. Phase 1 stores original bytes
in `uploads/{dataset_uuid}/original.csv` or `original.xlsx`. `DATA_DIR` can select
another local directory. User filenames never determine paths.

The registry is in memory: restarting can leave originals on disk without registered
metadata. No automatic recovery or orphan cleanup is implemented. API deletion
removes a registered original and its owned cleaned artifacts. Never commit sensitive datasets.

The Cleaning page now publishes `uploads/{dataset_uuid}/cleaned.zip` separately
from the original. This bounded internal bundle holds `manifest.json`,
`cleaned.csv` and `cleaned.xlsx`; only the individual data files are downloadable.
Publication uses `cleaned.tmp` followed by atomic replacement. One saved execution
per dataset is retained; unchanged executions reuse it and changed plans replace it.
Failed attempts publish a failure manifest without data files when storage is available.
Deletion removes only the two fixed derivative filenames and the original, never
recursively deletes unrelated files. Registry recovery and orphan cleanup after
process restarts remain outside this enhancement. See
[cleaned export lifecycle and limits](../docs/cleaned-dataset-export.md).
