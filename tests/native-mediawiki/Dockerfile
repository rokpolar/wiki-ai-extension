FROM mediawiki:1.45.3
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone https://github.com/wikimedia/mediawiki-extensions-Cargo.git extensions/Cargo \
    && git -C extensions/Cargo checkout c6118d80aac059ac34a78cdddc59c20b39530730 \
    && git clone https://github.com/wikimedia/mediawiki-extensions-PageForms.git extensions/PageForms \
    && git -C extensions/PageForms checkout 4438da166216ff898ea99729c9af19da4ee6e9f7
