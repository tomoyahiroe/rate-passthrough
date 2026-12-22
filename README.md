# rate-passthrough

日本銀行の政策金利の変更は、ほかの金利にどれだけ、どの速さで波及するのか。銀行の預金金利への転嫁(金利パススルー)を、公表統計と、各行の店頭金利を毎日収集したデータで分析するプロジェクトです。2026年12月17〜18日の金融政策決定会合の前後を中心に観測しています。研究計画は `proposal.pdf` を参照してください。

- 中間報告(記述統計):`report/index.md`。PDFは `bash report/build.sh` で作成します(下記)。
- 収集期間:2026年12月9日〜(2027年1月下旬以降まで継続予定)

## 構成

```
collector/banks.toml       銀行の一覧:URL、業態、robots.txt・利用規約の確認結果
collector/fetch.py         毎日の取得(robots.txt を確認、1ページにつき1日1回)
collector/parse.py         保存したページ → data/rates.csv(全日分を作り直す。問題は data/parse_issues.csv)
collector/survey.py        対象を増やすための候補銀行の調査 → data/survey/
systemd/                   ユーザータイマー:毎日10時ごろ(日本時間)に取得と集計を実行
data/raw/YYYY-MM-DD/       取得したページそのもの(gitignore:再配布不可)
data/fetch_log.csv         取得1回につき1行:成否、HTTPコード、サイズ、sha256
data/rates.csv             date, bank, bank_type, product (futsu|teiki), term_m, rate, as_of
history/fetch_history.py   公表統計のダウンロード(日本銀行API、財務省、全銀協TIBOR、フラット35、決定会合の日程)
history/build_history.py   → data/history/{official,policy_events,policy_changes}.csv(+ restricted/)
history/build_surprise.py  → data/history/surprises.csv:決定日ごとの国債利回りの日次変化(政策サプライズ)
history/fetch_notices.py   各行のお知らせ一覧 → 金利改定のお知らせの候補
history/build_notices.py   → data/history/announcements.csv(発表日、適用日、改定前後の金利)+ notice_issues.csv
history/fetch_wayback.py   同じ金利ページの過去の保存版(Internet Archive、2023年12月〜)
history/build_wayback.py   → data/history/wayback_{rates,changes,issues}.csv:お知らせとの独立した照合
history/build_levels.py    → data/history/savings_levels.csv:各決定日時点の各行の普通預金金利
intraday/fetch_intraday.py 株価・為替の1分足を毎日保存(Yahoo Finance、gitignore:公開しない)
report/                    中間報告(MyST Markdown → PDF)
PROGRESS.json              作業の進み具合(自宅サーバーのダッシュボード用)
env.nix                    Python 環境(bs4, lxml, pandas, matplotlib, statsmodels, pdfplumber)
```

取得と抽出はあえて分けています。ページを毎日そのまま保存しておくので、抽出プログラムの不具合やサイトのデザイン変更があってもデータは失われず、修正後に全日分を抽出し直せます。

## セットアップ(自宅サーバーでは設定済み)

```sh
nix-build env.nix -o .pyenv                       # Python 環境(GC root も兼ねる)
nix-build intraday/env.nix -o intraday/.env       # 分足の取得用(yfinance)
ln -sf $PWD/systemd/rate-fetch.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rate-fetch.timer
```

動作の確認:`systemctl --user list-timers rate-fetch.timer`、`tail data/fetch_log.csv`、`journalctl --user -u rate-fetch`

**注意:** ユーザータイマーは、そのユーザーの systemd が動いている間(ログイン中)しか実行されません。ログアウト中も実行するには `sudo loginctl enable-linger $USER` を実行します。`Persistent=true` により、実行できなかった回は次の起動時に実行されます。

## 収集の倫理

- robots.txt がページへのアクセスを許可し、利用規約が自動取得を禁止していない銀行だけを対象にしています(2026年12月9日に確認。結果は `banks.toml` の `tos`)。利用規約のページが見つからなかった6行は、robots.txt が許可していることから対象に含めています。
- 自動取得を遮断している銀行(みずほ、りそな、イオン)と、robots.txt で拒否している銀行(ソニー、SBI新生、東京スター)は除外しました。ブラウザを装うことはしていません。
- 研究目的であることが分かる User-Agent を使い、1ページにつき1日1回、リクエストの間隔は6秒以上です。
- 取得したページそのものは公開せず、抽出した金利の数値とコードのみを公開します。

## 公表統計(`data/history/`)

`history/fetch_history.py` でダウンロードし、`history/build_history.py` で整形します。どちらも毎日の銀行の取得のあとに自動で実行され(`systemd/rate-fetch.service`)、いつでも手動で再実行できます。

| ファイル | 内容 | 出典・利用条件 |
|---|---|---|
| `official.csv` | 縦長形式 `source,series,label,freq,date,value`。日本銀行:基準貸付利率(日次)、無担保コール翌日物(日次)、預金種類別の店頭金利の平均(週次 2007年10月〜2022年3月、月次 2022年4月〜)、定期預金の新規受入金利(月次、1993年〜)、業態別の貸出約定平均金利(月次、1993年〜)。財務省:国債金利 1〜40年(日次、2000年〜) | 出典:日本銀行「時系列統計データ」(出典を明記すれば非商用で利用可)、財務省「国債金利情報」(公共データ利用規約 PDL1.0) |
| `policy_events.csv` | 2024年以降の決定会合:決定日、変更か据え置きか、公表文の題名、前後の基準貸付利率とコールレート。今後の会合は `scheduled` | 日本銀行 公表文・決定会合の日程 |
| `policy_changes.csv` | 2000年以降に基準貸付利率が変わった日(適用日。決定の翌営業日) | 日本銀行のデータから作成 |
| `surprises.csv` | 決定日ごとの国債1・2・5・10年の利回りの日次変化と、会合のない日の標準偏差で割った値(z) | 財務省のデータから作成 |
| `restricted/tibor.csv` | 全銀協日本円TIBOR(日次、2014年4月〜) | **全銀協TIBOR運営機関:私的利用・引用のみ — gitignore、公開しない** |
| `restricted/flat35.csv` | フラット35/20/50の最低・最高・最頻金利(月次、2026年12月〜) | **住宅金融支援機構:私的利用・引用のみ — gitignore** |

補足:

- 日本銀行の店頭金利の平均は全銀行の平均で、業態別の内訳はありません。銀行別・業態別にみられるのは、独自に収集した `data/rates.csv` だけです。
- フラット35の過去の推移はグラフでしか公表されていない(読み取れる精度は約±0.02%pt)ため、2026年12月から毎月記録しています。
- 2024年8月以降、政策金利(誘導目標)= 基準貸付利率 − 0.25% です(例:2026年12月18日の会合の前は1.25%)。

## 株価・為替の1分足(`data/intraday/restricted/`)

`intraday/fetch_intraday.py` が、銀行株(サンプルの銀行または持株会社)、TOPIX・日経225・銀行業のETF、ドル円の1分足を Yahoo Finance から取得します。Yahoo は直近7日分程度しか提供しないため、毎日の取得のあとに実行して蓄積しています。データは個人利用が前提のため gitignore しており、公開しません。

## 中間報告(MyST Markdown → PDF)

本文は `report/index.md` です。表・図と本文中の数値はすべて `report/build_stats.py` がデータから計算します。PDFは、Sphinx で HTML を作り、ヘッドレス Chromium で印刷して作成します。

```sh
nix-build report/env.nix -o report/.env                      # 初回のみ
nix-build '<nixpkgs>' -A ipaexfont -o report/.font           # 初回のみ(日本語フォント)
bash report/build.sh                                         # → report/report.pdf
```

`report/report.pdf` と `report/_generated/`(表・図)は生成物なので、リポジトリには含めていません。図6(12月18日の分足)は公開していない分足データから作るため、手元に分足データがある環境でのみ作成されます。
