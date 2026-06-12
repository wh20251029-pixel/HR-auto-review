# Result Schema

Counts are computed from runtime arrays. The final deliverable contains:

- `review_results.json`: summary plus `rows` for writeback and `records` for audit/debug detail.
- `review_results.csv`: flat writeback-ready rows.
- `review_results.xlsx`: flat writeback-ready rows.

For Feishu Bitable writeback, use `review_results.json.rows`, `review_results.csv`, or `review_results.xlsx`. Do not write internal/debug records directly.

## Final Writeback Columns

These are the only columns emitted to CSV/XLSX and `review_results.json.rows`:

```json
{
  "employee_id": "EMP0001",
  "attachment_count": 3,
  "attachment_names": "EMP0001_ID_Combined.pdf; EMP0001_Degree.pdf; EMP0001_LaborContract.pdf",
  "system_name": "王一凡",
  "id_legal_name": "王一凡",
  "id_gender": "男",
  "id_birth_date": "1994-03-12",
  "id_age": 32,
  "id_valid_from": "2020-01-01",
  "id_valid_to": "2035-01-01",
  "degree_name": "王一凡",
  "degree_level": "本科",
  "degree_school": "演练大学",
  "degree_major": "计算机科学与技术",
  "degree_graduation_date": "2016-06-30",
  "degree_certificate_no": "DEG-TRN-10000",
  "contract_employer": "某某科技有限公司（演练样例）",
  "contract_employee_name": "王一凡",
  "contract_employee_id": "EMP0001",
  "contract_title": "风控审核专员",
  "contract_term_from": "2025-03-01",
  "contract_term_to": "2027-02-28",
  "contract_probation": "3个月（演练）",
  "name_match": true,
  "id_not_expired": true,
  "age_in_range": true,
  "surname_top20": true,
  "no_glasses": true,
  "has_exception": false,
  "exception_reasons": ""
}
```

## Forbidden Final Columns

Never emit these fields in final writeback rows:

- `status`
- `extraction_status`
- `need_manual_review`

They may exist only inside intermediate debug artifacts such as `extracted_records.json` or `audit_result.json`.

## Recommended Lark Base Columns

- 员工ID
- 身份证姓名
- 系统姓名
- 性别
- 出生日期
- 证件开始日期
- 证件到期日期
- 学历姓名
- 学历
- 学校
- 专业
- 毕业日期
- 毕业证书编号
- 用人单位
- 合同员工姓名
- 合同工号
- 岗位
- 合同期限开始
- 合同期限结束
- 试用期
- 姓名一致
- 证件未过期
- 年龄合规
- 姓氏TOP20
- 未戴眼镜
- 异常原因
- 处理状态
