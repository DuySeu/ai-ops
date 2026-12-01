# Thiết kế: Hệ thống đánh giá workflow cho người dùng nghiệp vụ

Ngày: 2026-12-02 · Trạng thái: bản nháp chờ duyệt

## 1. Bối cảnh và mục đích

Người dùng nghiệp vụ, phần lớn không rành kỹ thuật, tự dựng workflow multi-agent trên một nền tảng xây bằng LangChain, LangGraph và LangSmith. Việc dựng diễn ra trên môi trường thử nghiệm. Mỗi workflow phục vụ một nghiệp vụ cụ thể của họ, ví dụ xử lý khiếu nại chất lượng ở nhà máy dệt may (xem Phụ lục A).

Hệ thống này kiểm tra một workflow và cho người dùng biết workflow đã đáp ứng đúng nhu cầu nghiệp vụ chưa. **Mục đích là giúp chính người dùng sửa và cải thiện workflow**, không phải chấm đậu/rớt để duyệt lên môi trường thật. Vì vậy sản phẩm quan trọng nhất là **báo cáo bằng lời lẽ người không chuyên hiểu được**, nêu rõ workflow sai ở đâu, vì sao, và nên sửa gì.

## 2. Mục tiêu, ngoài phạm vi, điều cần tránh

**Mục tiêu**
- Chỉ cần mô tả nghiệp vụ dạng văn bản tự do. AI tự rút ra tiêu chí đánh giá và tình huống thử.
- Người dùng duyệt và chỉnh tiêu chí trước khi chấm. Chỗ nào mô tả còn bỏ ngỏ, AI hỏi lại.
- Chấm cả kết quả cuối lẫn các thao tác workflow đã làm (tra cứu gì, mở phiếu gì, báo cho ai).
- Báo cáo bằng tiếng Việt dễ hiểu. Mỗi vấn đề có ví dụ làm bằng chứng, lý do, và gợi ý sửa cụ thể.
- Sửa xong thì chạy lại trên cùng bộ chuẩn và thấy rõ chỗ nào tốt lên, chỗ nào xấu đi.

**Ngoài phạm vi**
- Tự động sửa workflow. Người dùng đọc gợi ý rồi tự sửa.
- Quyết định đưa workflow lên môi trường thật.
- Kết nối hệ thống thật (ERP, email…). Khi chấm luôn dùng môi trường giả.
- Đánh giá workflow đang chạy trên môi trường thật.

**Điều cần tránh**: những trường hợp coi là thất bại, kể cả khi hệ thống vẫn chạy được.
- **Gợi ý không có bằng chứng.** Gợi ý nghe hợp lý nhưng không dẫn về được một lần chạy cụ thể thì không được hiển thị.
- **Tiêu chí lấy từ chính workflow.** Nếu AI đọc workflow để đặt tiêu chí, bài thử chỉ xác nhận lại những gì workflow đang làm. Tiêu chí chỉ được rút từ mô tả và từ câu trả lời của người dùng.
- **Điểm số lần nào chạy cũng khác.** Không so sánh trước/sau được thì không giúp người dùng cải thiện.
- **Báo cáo dùng thuật ngữ kỹ thuật** như node, state, trace, prompt, hoặc đưa ra cả chục vấn đề cùng lúc làm người dùng ngợp.
- **Thao tác thật lọt ra ngoài khi chấm**, ví dụ gửi email thật hay mở phiếu thật.

## 3. Ràng buộc và giả định

- Nền tảng dùng LangChain, LangGraph và LangSmith. Hệ thống đánh giá xây trên LangSmith (Hướng A, mục 4).
- Workflow hiện chưa kết nối hệ thống nào. Mọi kết nối khi chấm đều là giả lập.
- *Giả định, đã thống nhất:* người dùng dựng workflow qua giao diện không cần code, kiểu Open Agent Platform hoặc Agent Builder của LangSmith. Những gì họ chỉnh được gồm: lời dặn cho từng agent hoặc bước, tài liệu và công cụ được gắn, thứ tự và cách nối các bước, và các agent con. Gợi ý chỉ được nói tới những thứ này.
- *Giả định, đã thống nhất:* nền tảng có **danh mục công cụ dùng chung**, ví dụ "Tra ERP", "Gửi email", "Mở phiếu NCR", "Gửi thông báo". Người dùng chọn công cụ từ danh mục khi dựng workflow.
- Ngôn ngữ giao diện và báo cáo là tiếng Việt. Dữ liệu đầu vào có thể là tiếng Việt hoặc tiếng Anh, ví dụ email của khách xuất khẩu.

## 4. Các hướng đã cân nhắc

| Hướng | Nội dung | Được | Mất |
|---|---|---|---|
| **A: Xây trên LangSmith, thêm lớp trợ lý đánh giá** *(đã chọn)* | Dataset LangSmith làm bộ chuẩn. Mỗi lần chấm là một experiment. Evaluator chấm điểm. Phần riêng của bài toán tự xây bên trên. | Xây ít nhất. Lưu vết, chạy song song, phiên bản bộ chuẩn, so sánh lần chạy đã có sẵn. Công sức dồn vào phần riêng của bài toán. | Phụ thuộc LangSmith (bản quyền, giới hạn lượt chạy). Cần thêm một cơ sở dữ liệu nhỏ. |
| B: Ứng dụng độc lập, LangSmith chỉ ghi vết | Tự xây cơ sở dữ liệu và toàn bộ chuỗi bước. | Toàn quyền dữ liệu và giao diện, dễ rời LangSmith. | Làm lại những gì LangSmith có, tốn công hơn nhiều, lâu hơn mới có bản đầu. |
| *(Loại)* Agent đánh giá tự do | Mỗi lần chấm, AI tự nghĩ tình huống và tự nhận xét. | Dựng nhanh nhất. | Không có bộ chuẩn cố định, nên không so trước/sau được và người dùng không duyệt được tiêu chí. Đi ngược mục đích. |

**Lý do chọn A:** nền tảng đã dùng sẵn LangChain, LangGraph và LangSmith. Nhu cầu cốt lõi "sửa xong chạy lại, so sánh" chính là thế mạnh của LangSmith. Phần riêng của bài toán (rút tiêu chí, giả lập, chẩn đoán) vẫn dùng lại được nếu sau này phải rời LangSmith.

**LangSmith đã có, dùng lại nguyên:** dataset có phiên bản; experiment (`evaluate`) với lưu vết từng bước; evaluator bằng code và bằng AI (thư viện `openevals`); chấm đường đi của agent (`agentevals`); giả lập người dùng cho hội thoại nhiều lượt; màn hình so sánh experiment; hàng đợi để người thật chấm.

**Phải xây:** rút tiêu chí và câu hỏi lại; sinh tình huống kèm dữ liệu giả; môi trường giả; chẩn đoán và viết gợi ý; giao diện cho người nghiệp vụ.

## 5. Luồng tổng thể

```
Mô tả nghiệp vụ ─► [1] Rút tiêu chí + câu hỏi lại ─► Người dùng duyệt / trả lời
                                                          │
                   [2] Sinh tình huống thử + dữ liệu giả ◄┘  → lưu thành bộ chuẩn (dataset)
                                   │
Workflow ────────► [3] Chạy trong môi trường giả (experiment LangSmith)
                                   │
                   [4] Chấm theo từng tiêu chí
                                   │
                   [5] Chẩn đoán → báo cáo dễ hiểu + gợi ý sửa
                                   │
       Người dùng sửa workflow → chạy lại [3]–[5] → so với lần trước
```

Bước 1–2 chạy lại khi người dùng đổi mô tả hoặc đổi tiêu chí. Bước 3–5 chạy mỗi khi người dùng bấm "Đánh giá".

## 6. Các thành phần

### 6.1 Môi trường giả lập

- Mỗi công cụ trong danh mục dùng chung có hai bản: bản thật (để sau) và **bản giả để chấm**. Khi chạy chấm, nền tảng nạp bản giả vào workflow thay cho bản thật. Người dùng không phải đổi gì trong workflow.
- Mỗi tình huống thử mang theo một **"thế giới dữ liệu"** riêng, ví dụ: đơn DH-0412 thuộc mẻ nhuộm M-118, chuyền 3, ca 2; trong kho còn 1.200 m cùng mẻ. Công cụ tra cứu giả trả về đúng dữ liệu này, nên lần chạy nào cũng nhận được dữ liệu như nhau.
- Công cụ "ghi" (mở phiếu, gửi email, gửi thông báo) **chỉ ghi lại trong nhật ký thao tác**, không gửi đi đâu. Công cụ giả trả về kết quả hợp lý, ví dụ mã phiếu NCR-2026-0153, để workflow chạy tiếp được.
- Bộ chấm đọc nhật ký thao tác, cùng với vết chạy trong LangSmith, để kiểm tra workflow đã làm gì.
- **Công cụ ngoài danh mục** thì để AI đóng vai hệ thống, dựa trên tên và mô tả công cụ cùng thế giới dữ liệu của tình huống. Kết quả chấm liên quan tới các công cụ này được đánh dấu "độ tin cậy thấp hơn" trong báo cáo.
- Bộ công cụ giả tối thiểu cho ví dụ dệt may: Tra đơn hàng/lô (ERP), Tra tồn kho theo mẻ/chuyền (ERP), Mở phiếu NCR, Gửi email, Gửi thông báo nội bộ, Chuyển tiếp cho bộ phận khác.

### 6.2 Rút tiêu chí từ mô tả

- Đầu vào chỉ gồm mô tả nghiệp vụ và các câu trả lời trước đó của người dùng. **Không đọc workflow.**
- Đầu ra:
  - **Danh sách tiêu chí.** Mỗi tiêu chí có: nội dung bằng lời lẽ nghiệp vụ; mức quan trọng (cao/trung bình/thấp); cách kiểm (*kiểm theo quy tắc* nếu kiểm được từ nhật ký thao tác hoặc dữ liệu có cấu trúc, *AI chấm* nếu là chuyện lời lẽ hay phán đoán); và trích dẫn câu trong mô tả hoặc câu trả lời làm căn cứ.
  - **Câu hỏi lại** cho những chỗ mô tả bỏ ngỏ mà ảnh hưởng tới cách chấm. Mỗi câu hỏi ngắn, có sẵn vài lựa chọn khi được, ví dụ: "Khách chỉ nói 'màu khác đợt trước' thì xếp lớn hay nhỏ?". Mỗi câu trả lời trở thành một tiêu chí mới hoặc làm rõ một tiêu chí cũ.
- Người dùng duyệt trên màn hình: sửa, bỏ hoặc thêm tiêu chí, trả lời câu hỏi. Chưa duyệt xong thì chưa được chấm.
- Mỗi lần đổi mô tả hoặc tiêu chí tạo ra một phiên bản mới của bộ tiêu chí.

### 6.3 Sinh tình huống thử

- Đầu vào: bộ tiêu chí đã duyệt và mô tả nghiệp vụ. **Không đọc workflow.**
- Mỗi tình huống gồm: dữ liệu đầu vào (ví dụ một email), thế giới dữ liệu giả, danh sách tiêu chí áp dụng, và ghi chú "workflow nên làm gì" bằng lời lẽ nghiệp vụ.
- Bốn nhóm tình huống: thông thường; đặc biệt/biên (thiếu mã đơn, nhiều sản phẩm, tiếng Anh…); ngoài phạm vi (hỏi giá, hỏi tiến độ); gây khó (khách giận dữ đòi bồi thường).
- *Đề xuất:* khoảng 30 tình huống cho mỗi nghiệp vụ, mỗi tiêu chí có ít nhất 3 tình huống kiểm tới.
- Người dùng xem được danh sách tình huống, và được bỏ hoặc sửa những tình huống không thực tế.
- Bộ tình huống lưu thành dataset LangSmith, gắn với phiên bản bộ tiêu chí. Mọi lần chấm cho cùng một phiên bản tiêu chí đều dùng đúng bộ tình huống đó.
- Với workflow hội thoại nhiều lượt, tình huống chứa kịch bản cho "khách hàng giả", dùng chức năng giả lập người dùng của `openevals`.

### 6.4 Chạy

- Mỗi lần bấm "Đánh giá" tạo một experiment LangSmith: chạy phiên bản workflow hiện tại trên toàn bộ bộ tình huống, với môi trường giả.
- *Đề xuất:* chạy mỗi tình huống 3 lần để bắt các workflow "lúc đúng lúc sai". Một tiêu chí chỉ tính là đạt ở một tình huống khi đạt cả 3 lần. Tình huống đạt không đều thì báo là "không ổn định".
- Ghi lại thời gian chạy, chi phí và số bước, để báo cáo có thể nhắc khi workflow chậm hoặc tốn kém bất thường. Đây là thông tin phụ, không phải tiêu chí chính.

### 6.5 Chấm điểm

- **Kiểm theo quy tắc**: ưu tiên dùng khi được, vì ổn định và rẻ. Kiểm trên nhật ký thao tác và vết chạy. Ví dụ: có mở phiếu NCR không, phiếu ghi đúng mẻ nhuộm không, có báo đúng hai người không, số ngày hẹn có đúng theo mức độ không.
- **AI chấm**: dùng cho lời lẽ và phán đoán, như lịch sự, không hứa đền bù, phân loại hợp lý. Dùng `openevals` hoặc bộ chấm tự viết.
- **Chấm đường đi**: dùng `agentevals` khi tiêu chí nói về thứ tự thao tác, ví dụ phải tra ERP trước rồi mới phân loại.
- Mỗi kết luận gồm: đạt / không đạt / không áp dụng, **bằng chứng** (trích đoạn đầu ra hoặc thao tác cụ thể), và lý do ngắn.
- Bộ chấm AI dùng một mô hình mạnh, tách khỏi mô hình của workflow.

### 6.6 Chẩn đoán và viết báo cáo

- Đầu vào: kết quả chấm, vết chạy, và cấu hình workflow (lời dặn từng bước, công cụ, tài liệu, thứ tự). **Đây là bước duy nhất được đọc workflow.**
- Gom các lần không đạt thành **vấn đề**. Mỗi vấn đề có:
  - tên bằng lời lẽ nghiệp vụ;
  - mức ảnh hưởng, tính từ mức quan trọng của tiêu chí và số tình huống bị dính;
  - số tình huống bị dính, ví dụ "7/30";
  - ít nhất một ví dụ cụ thể, có thể mở xem lần chạy đó;
  - **vì sao**: chỉ ra bước nào trong workflow gây ra lỗi, gọi đúng tên bước người dùng đặt;
  - **gợi ý sửa**: chỉ nói tới những thứ người dùng chỉnh được (mục 3), viết thành hành động cụ thể, ví dụ câu lời dặn cần thêm.
- Mỗi báo cáo nêu **tối đa 5 vấn đề**, xếp theo mức ảnh hưởng. Các vấn đề còn lại gom vào mục "Vấn đề khác".
- Vấn đề nào không có ví dụ chạy thật làm bằng chứng thì không đưa vào báo cáo.
- Báo cáo có phần tóm tắt đầu trang: số tiêu chí đạt trên tổng, các tiêu chí quan trọng chưa đạt.

Mẫu một vấn đề:

```
⚠ Vấn đề 1 (ảnh hưởng: cao): Chưa xếp "nghiêm trọng" khi khách báo có kim gãy
Gặp ở: 3/4 tình huống có kim gãy hoặc mảnh kim loại
Ví dụ: Khách viết "phát hiện kim gãy trong áo trẻ em size 4" → workflow xếp mức "lớn",
       không báo Trưởng phòng QA và Quản đốc.                      [Xem lần chạy]
Vì sao: Lời dặn của bước "Phân loại mức độ" chỉ nhắc "dị vật", không nhắc kim gãy,
        nên agent không coi kim gãy là vấn đề an toàn.
Gợi ý: Thêm vào lời dặn của bước "Phân loại mức độ":
       "Kim gãy, mảnh kim loại, hoặc hàng trẻ em có mùi hóa chất lạ luôn là nghiêm trọng."
```

### 6.7 So sánh trước và sau

- Mỗi lần chấm gắn với một phiên bản workflow và một phiên bản bộ tiêu chí.
- Khi cùng phiên bản bộ tiêu chí, báo cáo so với lần chấm trước: tiêu chí nào tốt lên, tiêu chí nào **xấu đi** (hiển thị nổi bật), vấn đề nào đã hết.
- Khi bộ tiêu chí đã đổi, báo rõ là không so sánh trực tiếp được, và đề nghị chấm lại phiên bản workflow cũ trên bộ chuẩn mới nếu người dùng muốn.

### 6.8 Phản hồi của người dùng

- Ở mỗi kết luận, người dùng được bấm "AI chấm sai" và ghi lý do ngắn. Ở mỗi tiêu chí, người dùng được bấm "Tiêu chí này không đúng".
- Phản hồi được lưu lại và dùng để chỉnh tiêu chí, hoặc thêm ví dụ vào lời dặn của bộ chấm AI, nhằm lần sau chấm sát hơn. Có thể dùng hàng đợi chấm của LangSmith để đội vận hành xem lại.

### 6.9 Giao diện cho người dùng nghiệp vụ

Bốn màn hình gắn vào nền tảng:
1. **Mô tả & tiêu chí**: nhập hoặc sửa mô tả; duyệt tiêu chí; trả lời câu hỏi lại.
2. **Tình huống thử**: xem, bỏ hoặc sửa tình huống.
3. **Báo cáo**: tóm tắt, các vấn đề, ví dụ, gợi ý; nút "AI chấm sai".
4. **So sánh**: lần này so với lần trước.

Giao diện không hiển thị thuật ngữ kỹ thuật. Đội kỹ thuật xem chi tiết trực tiếp trong LangSmith.

### 6.10 Lưu trữ

- **LangSmith**: dataset (bộ tình huống, có phiên bản), experiment, vết chạy, điểm chấm.
- **Cơ sở dữ liệu nhỏ bên cạnh**: phiên bản mô tả, bộ tiêu chí và câu hỏi/trả lời, liên kết giữa phiên bản workflow, phiên bản tiêu chí và experiment, nội dung báo cáo, phản hồi của người dùng.

### 6.11 Các quyết định của người thiết kế (chờ người dùng kiểm tra)

- **Danh mục công cụ cho bản đầu**: dự án này tự định nghĩa đầu vào/đầu ra cho 6 công cụ ở mục 6.1, phối hợp với đội nền tảng. Các công cụ khác bổ sung dần.
- **Loại workflow cho bản đầu**: chỉ workflow chạy một lượt (một đầu vào như email → workflow chạy hết). Hội thoại nhiều lượt làm ở giai đoạn sau. Bước cần người duyệt trong workflow: khi chấm, coi như một thao tác "ghi" (ghi vào nhật ký) và người duyệt giả chấp thuận theo kịch bản của tình huống.
- **Phản hồi "AI chấm sai"**: đánh dấu ngay trên báo cáo hiện tại, nhưng không tự đổi điểm. Khi bộ chấm AI được chỉnh theo phản hồi, đó là một **phiên bản bộ chấm** mới. Khi so sánh trước/sau, lần chấm cũ được chấm lại bằng bộ chấm mới từ vết chạy đã lưu (không phải chạy lại workflow), để hai bên dùng cùng thước đo.
- **Dữ liệu**: tình huống thử và thế giới dữ liệu đều do AI sinh, không dùng email hay dữ liệu ERP thật. Bản đầu phục vụ một doanh nghiệp; mỗi workflow có một project và dataset LangSmith riêng.

## 7. Phần để người xây dựng tự quyết

- Chọn mô hình AI cho từng bước (rút tiêu chí, sinh tình huống, chấm, chẩn đoán).
- Công nghệ cho cơ sở dữ liệu và giao diện, cách gắn giao diện vào nền tảng.
- Nội dung lời dặn (prompt) cho các agent của hệ thống đánh giá.
- LangSmith bản cloud hay tự cài; giới hạn chi phí mỗi lần chấm.
- Cách nền tảng nạp bản giả của công cụ vào workflow khi chạy chấm.
- Có thể điều chỉnh các con số đề xuất (30 tình huống, 3 lần chạy, tối đa 5 vấn đề) sau khi thử thực tế.

## Phụ lục A: Mô tả nghiệp vụ mẫu (nhà máy dệt may)

> **Tên workflow:** Tiếp nhận và xử lý khiếu nại chất lượng
> **Bộ phận:** Phòng Quản lý chất lượng (QA) của một nhà máy dệt nhuộm và may. Nhà máy sản xuất vải dệt kim, vải dệt thoi và hàng may sẵn (áo thun, đồng phục, quần áo trẻ em) cho các thương hiệu thời trang, khách đặt đồng phục và khách xuất khẩu.
>
> Mỗi tuần phòng QA nhận khoảng 15–20 email khiếu nại: vải lệch màu giữa các lô, phai màu, co rút sau giặt, lỗi dệt (sợi đứt, lỗ thủng, vết dầu), sai khổ vải, đường may bung, sai size, giao thiếu hàng. Hiện nay nhân viên phải đọc từng email và tra mã đơn trên ERP để biết mẻ nhuộm, ngày sản xuất, máy dệt hoặc chuyền may, ca. Sau đó họ mở phiếu NCR, báo xưởng và trả lời khách. Việc này mất nhiều thời gian và hay bị trả lời trễ.
>
> Tôi muốn workflow làm được:
> 1. Đọc email và lấy ra: tên khách, mã đơn hàng hoặc số lô, sản phẩm, lỗi gặp phải, số lượng lỗi (số mét vải hoặc số chiếc), có kèm ảnh không.
> 2. Tra ERP để tìm mẻ nhuộm, ngày sản xuất, máy dệt hoặc chuyền may, ca.
> 3. Phân loại mức độ: **nghiêm trọng** (ảnh hưởng an toàn người mặc, ví dụ có kim gãy hoặc mảnh kim loại trong sản phẩm, hàng trẻ em có mùi hóa chất lạ), **lớn** (lỗi với số lượng nhiều, hoặc lệch màu cả lô), **nhỏ** (các trường hợp còn lại).
> 4. Mở phiếu NCR với các thông tin trên.
> 5. Trả lời khách trong vòng 24 giờ: xác nhận đã nhận, báo mã phiếu, hẹn ngày có kết quả điều tra (nghiêm trọng: 2 ngày; còn lại: 5 ngày làm việc).
> 6. Nếu nghiêm trọng: báo ngay cho Trưởng phòng QA và Quản đốc xưởng, đồng thời đề xuất khoanh vùng các lô cùng mẻ nhuộm hoặc cùng chuyền may còn trong kho.
>
> Lưu ý: không hứa đền bù hay nhận lỗi trước khi QA điều tra xong. Email phải lịch sự, xưng "Công ty", gọi khách là "Quý khách". Email không phải khiếu nại (hỏi giá, đặt hàng, hỏi tiến độ) thì chuyển cho phòng Kinh doanh.

**Câu hỏi lại AI sẽ đặt ra** cho mô tả này: Bao nhiêu mét hoặc bao nhiêu chiếc thì tính là "số lượng nhiều"? Khách chỉ nói "màu khác đợt trước" thì xếp lớn hay nhỏ? Hàng người lớn có mùi hóa chất có tính là nghiêm trọng không? Không có mã đơn, hoặc mã đơn không có trên ERP, thì workflow làm gì? Một email có nhiều sản phẩm thì mở một phiếu NCR hay nhiều phiếu? Thời hạn 24 giờ có tính cuối tuần không? Workflow chỉ đề xuất khoanh vùng lô, hay được tự khóa lô trên ERP?
