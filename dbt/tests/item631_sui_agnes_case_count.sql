select 'expected exactly four labeled Sui timing cases' as failure
where (select count(*) from {{ ref('mart_item631__sui_agnes_cases') }}) != 4
