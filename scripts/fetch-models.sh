#!/usr/bin/env bash
# Download Essentia's ONNX models for music-analyze into its state directory (/state/models).
# Models: https://essentia.upf.edu/models.html, MTG, non-commercial licence (CC BY-NC-SA 4.0).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
state=${ANALYZER_STATE_DIR:-$(grep -s '^ANALYZER_STATE_DIR=' .env | cut -d= -f2- || true)}
target=${1:-${state:-config/analyzer}/models}
base=https://essentia.upf.edu/models
mkdir -p "$target"
while read -r sum path; do
  file=$target/${path##*/}
  if [[ -f $file ]] && echo "$sum  $file" | sha256sum --check --quiet >/dev/null 2>&1; then continue; fi
  for attempt in 1 2 3 4 5 6; do
    curl -sSf --connect-timeout 20 --max-time 900 -o "$file.part" "$base/$path" && break
    sleep 5
  done
  echo "$sum  $file.part" | sha256sum --check --quiet
  mv "$file.part" "$file"
done <<'MODELS'
a280825b334797cf677939db8cd5762c0392aedd0ca6415dbc1cd083f045e43c feature-extractors/discogs-effnet/discogs-effnet-bsdynamic-1.onnx
a2e85b2e7372d5f8e0f35bdd6aeae1139f101087d183d0b2fb60b0ea0f01a0ff feature-extractors/discogs-effnet/discogs-effnet-bsdynamic-1.json
f914b27f066cbdfdf450bf2d373ff084c7bb7145812ef994f1c058cbdef79354 feature-extractors/maest/discogs-maest-30s-pw-2.onnx
da598a3d5e510739699e629e7cf2de7c09a892864fe85aadecf257c5050ca82d feature-extractors/maest/discogs-maest-30s-pw-2.json
0ca322819ef137b4b87e9866bffe7370a630e6f1165184ec106326cef6f81e06 classification-heads/mood_happy/mood_happy-discogs-effnet-1.onnx
ed4601bc396b23367d29cf45aa327366cdfdbd3e2baeb7a3f7893237f1ffd9e6 classification-heads/mood_happy/mood_happy-discogs-effnet-1.json
1a50d11c23181bdfdeabc7d6032a2dad829dfc19c3776d2ee57ef1724cb08805 classification-heads/mood_sad/mood_sad-discogs-effnet-1.onnx
7f2c00099ad8255af33e43ab77d1ac2c86a1dd9f46d3e5ea2a9a52246f5033d9 classification-heads/mood_sad/mood_sad-discogs-effnet-1.json
de36550b5d1660791ad732ed6de6ebfdc3e65dcf50b928b2578ddf103dbfb400 classification-heads/mood_aggressive/mood_aggressive-discogs-effnet-1.onnx
81773e95d78db1b93283d73b2d06344d1ff79685b57d9428a40d47fdfcf537b8 classification-heads/mood_aggressive/mood_aggressive-discogs-effnet-1.json
8ba6515a1e5943a72b3b475e3a25fc7a2ff04142c3eaa6aa0716fca371efdfff classification-heads/mood_relaxed/mood_relaxed-discogs-effnet-1.onnx
86c0fe1c2c6d49bf08537bc2d3a602204feaede011ed119c1fc6c36270f60e6a classification-heads/mood_relaxed/mood_relaxed-discogs-effnet-1.json
c50ac2106ec2f209dd04ad48756582df0e3f3512235310d1a4a3fcc453745f04 classification-heads/mood_party/mood_party-discogs-effnet-1.onnx
a7f15c6e05db7c3e9226646a87162ebb9cc00aea8bdbbc910aedafa7f4a8fdfb classification-heads/mood_party/mood_party-discogs-effnet-1.json
9ce9b8c44f1dd5df5ffc124e5d41d67acf254232c1b90c7e057e079ab7cead73 classification-heads/danceability/danceability-discogs-effnet-1.onnx
589e61dc05f0d7935be4b5fa7ab4341e5dc7cfecc6898f83503558564790cd75 classification-heads/danceability/danceability-discogs-effnet-1.json
MODELS
echo "Models ready in $target"
