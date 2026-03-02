
document.addEventListener('DOMContentLoaded', function () {
    const roleIdInput = document.querySelector('input[name="role_id"]');
    const roleNameInput = document.querySelector('input[name="role_name"]');

    roleIdInput.addEventListener('change', function () {
        const roleId = roleIdInput.value;

        if (roleId) {
            fetch(`/get-role-name/?role_id=${roleId}`)
                .then(response => response.json())
                .then(data => {
                    if (data.role_name) {
                        roleNameInput.value = data.role_name;
                    } else {
                        roleNameInput.value = '';
                    }
                });
        }
    });
});
