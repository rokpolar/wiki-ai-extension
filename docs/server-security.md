# 서버 보안 구성

OS : Ubuntu 24.04.04 LTS(Noble)
Architecture : aarch64(arm64)
First Date : 2026-06-03
Basic services : UFW, Fail2Ban, OpenSSH, Nginx, AppArmor, unattented-upgrades, Certbot

공개 웹 트래픽은 cloudflare를 거치고 cloudflare 80/443 포르만 허용합니다.
관리자 접속은 SSH port + 공개키 인증 + fail2ban으로 보호합니다.
미디어위키와 ai-extension은 Docker에서 구동됩니다. localhost 및 docker 브릿지에만 바인딩하여 외부 노출을 최소화합니다.

1. UFW
UFW는 linux iptable을 설정하는 방화벽 관리 도구입니다. 표준, 가독성, nftables 지원을 고려하여 선택하였습니다.
22/tcp의 기본 SSH 포트를 차단하고 별도의 SSH 포트를 공개합니다.
Cloudlfare IP대역만 지원하는 80, 443/tcp 포트를 열어놓습니다. 나머지는 명시적으로 닫아놓습니다.

UFW sysctl 연동 (/etc/ufw/sysctl.conf)
redirect 기반 중간자 공격 완화
IPv6 redirect 차단
smurf류 공격 완화
잘못된 ICMP 응답 무시

3. Cloudfalre Origin 보호
/usr/local/sbin/update-cloudflare-ips.sh

4. OpenSSH
22번 포트를 차단하고 다른 포트를 열어서 외부 스캔을 근본적으로 차단, 비밀번호 인증이 아니라 공개키 보안을 사용
우분투 표준 PAM 연동 (UsePAM | yes) 
PAM은 리눅스 시스템에서 사용하는 인증 모듈로 서비스에 대한 사용자의 권한을 제어한다. 기존에는 응용프로그램이 사용자의
정보가 담긴 etc/passwd 파일에 대한 접근 권한이 있어야 하여 보안상의 위험이 존재하였다.
- 인증이 필요한 응용프로그램은 passwd 파일을 열람하지 않고 PAM 모듈로 사용자 인증을 요청한다
- PAM은 인증을 요청한 사용자의 정보를 가지고 결과를 도출하여 응용프로그램에 전달한다.



