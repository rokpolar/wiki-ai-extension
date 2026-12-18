# SFFWiki 3D Build Studio 트래픽 절감

Oracle 송신량을 가장 확실하게 줄이는 방법은 **GLB와 Basis를 R2 커스텀 도메인으로 분리**하는 것이다. 앱과 API는 sffwiki.org에 유지한다. 외부 스토리지를 준비하는 동안에는 기존 도메인에서 Brotli와 Cloudflare 캐시를 적용한다. 아래 구성은 로컬에서 준비한 예시이며 운영 서버에는 적용하지 않았다.

## 파일별 실측

단위는 바이트다. gzip과 Brotli는 최적화된 파일을 각각 독립적으로 레벨 6으로 압축했다. 두 인코딩을 중첩하지 않는다.

| 파일 | 삼각형 | 원본 | 최적화 | gzip | Brotli |
|---|---:|---:|---:|---:|---:|
| SF1000.glb | 323,752 | 9,367,288 | 7,382,080 | 4,053,871 | 3,645,994 |
| B850-I.glb | 256,416 | 3,290,980 | 2,684,528 | 1,668,342 | 1,679,551 |
| PA120.glb | 233,144 | 1,838,904 | 1,838,904 | 1,287,713 | 1,028,114 |
| RTX5090FE.glb | 120,164 | 1,513,272 | 1,081,856 | 762,403 | 756,813 |
| TridentZ5.glb | 161,528 | 824,408 | 758,540 | 574,253 | 563,447 |
| T1.glb | 83,944 | 464,600 | 464,600 | 304,821 | 303,930 |
| LP-P8.glb | 181,620 | 1,393,664 | 1,393,664 | 905,236 | 892,740 |
| basis_transcoder.js | — | 57,529 | 57,529 | 15,081 | 14,640 |
| basis_transcoder.wasm | — | 527,333 | 527,333 | 244,572 | 229,495 |
| 합계 | | 19,277,978 | 16,189,034 | 9,816,292 | 9,114,724 |

원본 대비 파일 용량은 16.0% 줄었다. 최적화 후 gzip은 추가 39.4%, Brotli는 추가 43.7%를 줄인다. 원본도 이미 Brotli로 전송했다면 11,242,020 → 9,114,724 B로 18.9% 절감이다. 운영 응답의 실제 인코딩은 별도 확인해야 한다.

## 원인과 보존 범위

7종 모두 원본부터 EXT_meshopt_compression과 KHR_mesh_quantization을 사용한다. 기존 pack_glb.mjs는 glTF Transform의 meshopt 변환을 사용한다. 이번에는 재양자화와 메시 병합을 피하고 기존 압축 스트림을 유지했다. 삼각형은 메시별 primitive 인덱스 수를 3으로 나눠 합산했다. 중복은 압축된 bufferView 바이트가 동일한 경우만 집계했다.

- **SF1000**은 배기 패널 한 primitive가 115,688개, 삼각 타공 그릴이 24,052개다. UV 3,283,912 B, 위치 2,030,065 B, 탄젠트 1,242,783 B, 노멀 1,093,583 B다. PNG 8개(512² 2개, 256² 6개)는 1,230,927 B다. 중복 스트림 13개는 64,979 B에 불과하다. float UV를 1/8192 간격으로 반올림하고 Meshopt EXPONENTIAL 필터로 저장했다. 각 축 오차는 최대 1/16384 UV(512px 기준 0.03125px)다. 위치, 인덱스, 탄젠트, 노멀은 그대로다.
- **B850-I**는 납땜면 43,680개, DDR5 슬롯 두 곳에 각각 31,104개인 primitive가 있다. 동일 바이트 스트림은 없다. 위치 982,991 B와 PNG 6개 합계 1,294,362 B가 크다. 해상도는 2040×2040 두 장, 960×960, 630×4050, 1826×330, 2528×704다. 작은 실크 인쇄를 유지하도록 해상도를 보존했다.
- **PA120**은 방열핀 두 곳에 각각 92,664개가 있다. 텍스처와 완전히 동일한 중복 스트림이 없어 원본을 유지했다. 반복 패턴은 Brotli에서 44.1% 줄었다.
- **RTX5090FE**는 동일한 512² PNG 두 장(각 307,918 B)을 한 저장 영역으로 공유한다. **TridentZ5**는 접점 primitive 두 개가 각각 67,968개이며 2520×336, 1254×450 PNG를 변환했다.
- PNG는 cwebp 1.6.0의 lossless 및 exact 옵션으로 더 작아진 경우에만 교체했다. 이번 18장은 모두 변환됐고 ImageMagick으로 디코딩한 RGBA가 동일했다. 브라우저에 WebP 및 로더에 EXT_texture_webp 지원이 필요하다. 노드와 재질 이름(Text, Text.001, Text.002, 23 PCIe edge 등), 계층, 변환, extras, RGB 및 emissive 설정은 원본 JSON과 비교한다.

## 재현

prototypes/build-studio에서 실행한다. 프로젝트 의존성과 cwebp(libwebp)가 필요하다. 이번 로컬 원본은 Git에서 제외한 .original-models에 보관했다. 다른 환경에서는 원본 GLB를 별도로 확보해야 한다. 일괄 변환 입력은 최초 Meshopt GLB 5종이며 이미 변환한 WebP 파일을 다시 입력하지 않는다.

```sh
node scripts/ops/optimize-hardware.mjs .original-models public/models
node scripts/ops/verify-models.mjs .original-models public/models
npm run typecheck
VITE_BASE=/build-studio/ npm run build
node scripts/ops/precompress-assets.mjs
```

검증 스크립트는 Node에서 Three.js GLTFLoader로 두 폴더의 씬, 월드 행렬, 경계, 인덱스 수와 재질을 비교한다. 이미지 디코딩은 모의 처리하므로 배포 전 브라우저에서 라벨, 반사, 발광과 부품 장착 상태도 확인한다. 마지막 명령은 빌드가 지우는 dist 아래에 .gz와 .br을 생성하므로 매 빌드 후 실행한다.

## 월 10 TB 시뮬레이션

[Oracle 가격표의 APAC 월 무료 송신 구간](https://www.oracle.com/cloud/price-list/)을 보수적으로 10¹³ B, 한 달 30일로 잡았다. 풀로드는 캐시 없이 GLB 7개와 Basis 2개를 모두 한 번씩 받는 경우다. 실제 사용자는 케이스 선택과 KTX2 사용 여부에 따라 일부만 받을 수 있다. 앱 번들, 다른 위키 페이지, API, 헤더와 재시도는 제외했다.

| 전송 방식 | 풀로드 MB | 월 방문자 상한 | 평균 DAU 상한 |
|---|---:|---:|---:|
| 원본 무인코딩 | 19.278 | 518,726 | 17,290 |
| 원본 gzip | 12.396 | 806,680 | 26,889 |
| 원본 Brotli | 11.242 | 889,519 | 29,650 |
| 최적화 무인코딩 | 16.189 | 617,702 | 20,590 |
| 최적화 gzip | 9.816 | 1,018,714 | 33,957 |
| 최적화 Brotli | 9.115 | 1,097,125 | 36,570 |

월 방문자는 1인당 월 1회, DAU는 1인당 하루 1회 풀로드라는 별도 가정이다. 월 순방문자가 평균 4회 풀로드하면 월 방문자 상한은 표의 1/4이다. 다른 서비스에 30%를 남기면 최적화 Brotli 기준 약 25,600 DAU다.

예상 OCI 송신량은 방문 횟수 × 풀로드 바이트 × 브라우저가 새로 받는 바이트 비율 × CDN에서 원본으로 요청하는 바이트 비율이다. 월 100만 회에 브라우저 캐시가 없고 CDN 바이트 적중률이 95%라면 같은 Brotli 인코딩 기준 약 456 GB다. 엣지와 원본 구간의 인코딩이 다르면 원본 로그의 전송 바이트를 사용한다.

## Nginx 구성

기존 프록시가 파일을 전달한다면 다음 동적 압축 설정을 해당 server 또는 location에 병합한다. upstream이 이미 압축한 응답은 중복 압축하지 않는다. GLB 응답이 application/octet-stream이면 먼저 원본 MIME 매핑을 수정한다. Brotli 모듈이 없는 환경에서는 brotli 지시어를 제외한다.

```nginx
gzip on;
gzip_vary on;
gzip_min_length 1024;
gzip_comp_level 6;
gzip_types model/gltf-binary application/wasm application/javascript text/javascript;

# ngx_brotli filter 모듈이 있는 경우
brotli on;
brotli_comp_level 6;
brotli_types model/gltf-binary application/wasm application/javascript text/javascript;
```

무료 VM의 CPU 사용을 줄이려면 Nginx가 dist를 직접 읽을 때 사전 압축을 권장한다. 아래 예시는 /srv/www/build-studio가 dist를 가리키고 두 static 모듈이 설치된 경우다. 현재의 고정 파일명은 짧게 캐시한다.

```nginx
location ~ ^/build-studio/(models|basis)/.+\.(glb|wasm|js)$ {
    root /srv/www;
    types {
        model/gltf-binary glb;
        application/wasm wasm;
        application/javascript js;
    }
    gzip_static on;
    brotli_static on;
    add_header Vary Accept-Encoding;
    add_header Cache-Control "public, max-age=3600";
}
```

[NGINX gzip](https://nginx.org/en/docs/http/ngx_http_gzip_module.html), [gzip_static](https://nginx.org/en/docs/http/ngx_http_gzip_static_module.html), [ngx_brotli](https://github.com/google/ngx_brotli) 설정을 참고한다. 적용 전 nginx -t로 모듈과 문법을 확인한다. 같은 URL에 Accept-Encoding을 identity, gzip, br로 바꿔 Content-Type, Content-Encoding, Vary와 실제 다운로드 크기를 확인한다.

## 캐시와 오프로딩 선택

| 방식 | OCI 송신 영향 | 운영 조건 |
|---|---|---|
| sffwiki.org 앞단 Cloudflare | 엣지 미스, 만료, 재검증 때 원본 접근 | DNS 프록시와 두 경로 전용 Cache Rule 필요 |
| R2 Standard + 커스텀 도메인 | 두 경로의 직접 다운로드에 OCI 송신 0 | 별도 업로드, CORS, 저장 및 요청 비용 관리 |
| 브라우저 immutable | 같은 버전 재방문 시 재다운로드 감소 | 파일 변경 때 URL 교체 필수. 두 방식 모두에 적용 가능 |

1. 기존 도메인에서는 /build-studio/models/ 및 /build-studio/basis/ GET·HEAD만 캐시 대상으로 지정한다. [Cloudflare 기본 캐시 동작](https://developers.cloudflare.com/cache/concepts/default-cache-behavior/)은 확장자에 의존하므로 GLB도 명시한다. API와 개인화 응답은 제외한다. 반복 요청에서 CF-Cache-Status와 Age를 확인한다.
2. 장기적으로 [R2 커스텀 도메인](https://developers.cloudflare.com/r2/buckets/public-buckets/)을 연결하고 공개 에셋만 업로드한다. [R2 가격표](https://developers.cloudflare.com/r2/pricing/)상 인터넷 egress는 무료지만 저장량과 Class A/B 작업은 별도다. 엣지 캐시로 읽기 요청도 줄인다. r2.dev는 개발 용도로만 사용한다.
3. 예를 들어 dist/models와 dist/basis의 원본 파일을 releases/v1/models 및 releases/v1/basis에 올린다. MIME은 위와 같게 지정한다. .br이나 .gz를 원본 키에 그대로 올리지 않는다. R2는 Nginx처럼 압축본을 자동 선택하지 않으므로 엣지 압축 지원과 응답 헤더를 확인한다. [버킷 CORS](https://developers.cloudflare.com/r2/buckets/cors/)에서 https://sffwiki.org의 GET, HEAD를 허용하고 CSP가 있다면 connect-src에 에셋 호스트를 추가한다.
4. 아래 환경 변수로 빌드한다. 모델과 Basis만 외부로 가며 API는 /build-studio/api/...에 남는다. 미설정 시 로컬 경로를 사용한다. 설정 후 CDN 장애가 나면 자동으로 Oracle에 재요청하지 않는다. 로컬 파일을 유지하고 환경 변수를 빼고 다시 빌드하면 복귀할 수 있다.

```sh
VITE_BASE=/build-studio/ VITE_MODEL_BASE_URL=https://assets.sffwiki.org/releases/v1 npm run build
```

5. 버전 경로에는 Cache-Control: public, max-age=31536000, immutable을 적용하고 새 버전 파일을 먼저 올린 뒤 앱을 교체한다. 이전 경로는 기존 탭과 롤백을 위해 유지한다. 파일명에 콘텐츠 해시를 넣으면 변경된 파일만 무효화할 수 있지만 카탈로그와 Basis 로더 경로의 매핑이 필요하다. ?v= 방식은 CDN 캐시 키에 쿼리를 포함하고 파일마다 붙여야 한다. Basis 로더가 디렉터리 뒤에 파일명을 추가하므로 현재 구현은 버전 디렉터리가 가장 간단하다. 고정 URL과 앱 HTML에는 장기 immutable을 적용하지 않는다.
