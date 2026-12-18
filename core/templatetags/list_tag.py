from django.template.defaulttags import register


@register.filter
def eleindex(list, index):
    return list[index]


@register.filter
def strf_list(my_list_str):
    try:
        return ", ".join(eval(my_list_str))
    except Exception as e:
        return "-- --"


@register.filter
def in_list(value, the_list):
    return value in the_list


@register.filter
def in_list_non_strict(value, the_list):
    if not value or not the_list:
        return True
    return value in the_list


@register.filter
def is_sub_set(set1, set2):
    if not set1 or not set2:
        return True
    return set(set1).issubset(set(set2))
